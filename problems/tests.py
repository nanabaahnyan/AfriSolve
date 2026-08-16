import itertools
from unittest.mock import patch

from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import timedelta
from django.core.management import call_command
from problems.models import Problem, Escrow, EscrowTransaction, Message, Milestone
from problems.escrow_engine import release_milestone, attempt_pending_topup_releases
from problems.github_sync import parse_owner_repo, GitHubSyncError
from notifications.models import Notification
import decimal

User = get_user_model()

_mock_transfer_counter = itertools.count(1)


def _mock_transfer_result(*args, **kwargs):
    return {'status': True, 'transfer_code': f'mock_transfer_{next(_mock_transfer_counter)}'}


class EscrowMilestoneReleaseTestCase(TestCase):
    """Item 4: 70%/100% funding paths, release-math accuracy, and the
    never-release-more-than-funded top-up gate."""

    def setUp(self):
        self.poster = User.objects.create_user(username='esc_poster', password='pass123!', role='poster')
        self.developer = User.objects.create_user(
            username='esc_dev', password='pass123!', role='developer',
            paystack_recipient_code='RCP_test_esc_dev',
        )
        self.problem = Problem.objects.create(
            title='Escrow Milestone Project', category='Other', description='d',
            poster=self.poster, assigned_developer=self.developer, status='assigned',
        )
        # release_milestone() calls out to Paystack's real Transfer API otherwise
        # (our test users have no paystack_recipient_code on file, so a live
        # call would just fail) — tests shouldn't depend on live network calls.
        transfer_patcher = patch(
            'problems.escrow_engine.transfer_funds',
            side_effect=_mock_transfer_result,
        )
        self.mock_transfer_funds = transfer_patcher.start()
        self.addCleanup(transfer_patcher.stop)

    def make_escrow(self, funding_percent, agreed_cost=decimal.Decimal('1000.00')):
        return Escrow.objects.create(
            problem=self.problem, agreed_cost=agreed_cost,
            funding_percent_choice=funding_percent, proposed_by=self.poster, status='agreed',
        )

    def fund(self, escrow, amount, tx_type='deposit'):
        EscrowTransaction.objects.create(
            escrow=escrow, type=tx_type, amount=amount,
            paystack_reference=f'ref_{tx_type}_{escrow.id}_{amount}',
        )
        escrow.status = 'funded'
        escrow.save()

    def test_100_percent_funding_releases_without_blocking(self):
        escrow = self.make_escrow(100)
        self.fund(escrow, decimal.Decimal('1000.00'))
        m1 = Milestone.objects.create(problem=self.problem, title='M1', percentage_weight=decimal.Decimal('40.00'))
        m2 = Milestone.objects.create(problem=self.problem, title='M2', percentage_weight=decimal.Decimal('60.00'))

        ok1, msg1 = release_milestone(m1)
        self.assertTrue(ok1, msg1)
        escrow.refresh_from_db()
        self.assertEqual(escrow.amount_released, decimal.Decimal('400.00'))

        ok2, msg2 = release_milestone(m2)
        self.assertTrue(ok2, msg2)
        escrow.refresh_from_db()
        self.problem.refresh_from_db()
        self.assertEqual(escrow.amount_released, decimal.Decimal('1000.00'))
        self.assertEqual(escrow.status, 'completed')
        self.assertEqual(self.problem.status, 'completed')

    def test_70_percent_funding_blocks_beyond_deposit_then_topup_releases(self):
        escrow = self.make_escrow(70)
        self.fund(escrow, decimal.Decimal('700.00'))  # 70% of 1000
        m1 = Milestone.objects.create(problem=self.problem, title='M1', percentage_weight=decimal.Decimal('50.00'))  # 500
        m2 = Milestone.objects.create(problem=self.problem, title='M2', percentage_weight=decimal.Decimal('50.00'))  # 500

        ok1, msg1 = release_milestone(m1)
        self.assertTrue(ok1, msg1)
        escrow.refresh_from_db()
        self.assertEqual(escrow.amount_released, decimal.Decimal('500.00'))
        self.assertEqual(escrow.remaining_available(), decimal.Decimal('200.00'))

        # M2 needs 500 but only 200 remains in escrow — must block, never over-release.
        ok2, msg2 = release_milestone(m2)
        self.assertFalse(ok2)
        m2.refresh_from_db()
        escrow.refresh_from_db()
        self.assertEqual(m2.status, 'awaiting_topup')
        self.assertEqual(escrow.status, 'awaiting_topup')
        self.assertEqual(escrow.amount_released, decimal.Decimal('500.00'))  # unchanged

        # Poster tops up the remaining 30% — blocked milestone auto-retries.
        self.fund(escrow, decimal.Decimal('300.00'), tx_type='topup')
        attempt_pending_topup_releases(escrow)
        m2.refresh_from_db()
        escrow.refresh_from_db()
        self.assertEqual(m2.status, 'confirmed')
        self.assertEqual(escrow.amount_released, decimal.Decimal('1000.00'))
        self.assertEqual(escrow.status, 'completed')

    def test_release_amount_uses_decimal_and_rounds_half_up(self):
        escrow = self.make_escrow(100, agreed_cost=decimal.Decimal('333.33'))
        self.fund(escrow, decimal.Decimal('333.33'))
        m = Milestone.objects.create(problem=self.problem, title='M', percentage_weight=decimal.Decimal('33.33'))

        ok, msg = release_milestone(m)
        self.assertTrue(ok, msg)

        expected = (decimal.Decimal('333.33') * decimal.Decimal('33.33') / decimal.Decimal('100')).quantize(
            decimal.Decimal('0.01'), rounding=decimal.ROUND_HALF_UP
        )
        escrow.refresh_from_db()
        self.assertEqual(escrow.amount_released, expected)
        self.assertIsInstance(escrow.amount_released, decimal.Decimal)

    def test_no_escrow_on_problem_is_handled_gracefully(self):
        m = Milestone.objects.create(problem=self.problem, title='M', percentage_weight=decimal.Decimal('50.00'))
        ok, msg = release_milestone(m)
        self.assertFalse(ok)
        self.assertIn('no escrow', msg.lower())


class EscrowApiFlowTestCase(TestCase):
    """End-to-end: propose -> both parties agree -> poster funds (mock
    Paystack) -> milestone confirm releases funds — via the real API/SSR
    endpoints, not just the engine functions directly."""

    def setUp(self):
        self.admin = User.objects.create_user(username='esc_admin', password='pass123!', role='admin', is_staff=True)
        self.poster = User.objects.create_user(username='api_poster', password='pass123!', role='poster')
        self.developer = User.objects.create_user(
            username='api_dev', password='pass123!', role='developer',
            paystack_recipient_code='RCP_test_api_dev',
        )
        self.problem = Problem.objects.create(
            title='API Flow Project', category='Other', description='d',
            poster=self.poster, assigned_developer=self.developer, status='assigned',
        )
        transfer_patcher = patch(
            'problems.escrow_engine.transfer_funds',
            side_effect=_mock_transfer_result,
        )
        self.mock_transfer_funds = transfer_patcher.start()
        self.addCleanup(transfer_patcher.stop)

    def test_full_deposit_to_milestone_release_flow(self):
        admin_c = Client()
        admin_c.login(username='esc_admin', password='pass123!')
        r = admin_c.post(f'/api/problems/{self.problem.id}/escrow/propose/', {
            'agreed_cost': '1000.00', 'funding_percent_choice': 100,
        }, content_type='application/json')
        self.assertEqual(r.status_code, 201, r.content)
        escrow = Escrow.objects.get(problem=self.problem)
        self.assertEqual(escrow.status, 'agreed')

        Milestone.objects.create(problem=self.problem, title='M1', percentage_weight=decimal.Decimal('100.00'))

        poster_c = Client()
        poster_c.login(username='api_poster', password='pass123!')
        r = poster_c.patch(f'/api/problems/escrow/{escrow.id}/agree/')
        self.assertEqual(r.status_code, 200, r.content)

        r = poster_c.patch(
            f'/api/problems/escrow/{escrow.id}/verify/',
            data='{"reference": "mock_ref_1"}', content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        escrow.refresh_from_db()
        self.assertEqual(escrow.status, 'funded')
        self.assertEqual(escrow.amount_funded, decimal.Decimal('1000.00'))

        milestone = Milestone.objects.get(problem=self.problem, title='M1')
        milestone.status = 'submitted'
        milestone.save()

        r = poster_c.post(f'/problems/{self.problem.id}/milestones/confirm/', {'milestone_id': milestone.id})
        self.assertEqual(r.status_code, 302)
        escrow.refresh_from_db()
        milestone.refresh_from_db()
        self.assertEqual(milestone.status, 'confirmed')
        self.assertEqual(escrow.amount_released, decimal.Decimal('1000.00'))
        self.assertEqual(escrow.status, 'completed')


class EscrowAutoReleaseCommandTestCase(TestCase):
    def setUp(self):
        self.poster = User.objects.create_user(username='auto_poster', password='pass123!', role='poster')
        self.developer = User.objects.create_user(username='auto_dev', password='pass123!', role='developer')
        self.problem = Problem.objects.create(
            title='Build AfriSolve Hub', category='Software Development',
            description='Need a beautiful escrow platform.',
            poster=self.poster, assigned_developer=self.developer, status='assigned',
        )
        transfer_patcher = patch(
            'problems.escrow_engine.transfer_funds',
            side_effect=_mock_transfer_result,
        )
        self.mock_transfer_funds = transfer_patcher.start()
        self.addCleanup(transfer_patcher.stop)

    def test_auto_release_management_command(self):
        """The check_escrows command auto-releases a funded escrow's
        remaining balance once its 7-day review window has expired."""
        escrow = Escrow.objects.create(
            problem=self.problem, agreed_cost=decimal.Decimal('2000.00'),
            funding_percent_choice=100, proposed_by=self.poster, status='funded',
        )
        EscrowTransaction.objects.create(escrow=escrow, type='deposit', amount=decimal.Decimal('2000.00'), paystack_reference='ref_auto')
        escrow.completed_at = timezone.now() - timedelta(days=8)
        escrow.save()

        call_command('check_escrows')

        escrow.refresh_from_db()
        self.problem.refresh_from_db()

        self.assertEqual(escrow.status, 'completed')
        self.assertEqual(escrow.amount_released, decimal.Decimal('2000.00'))
        self.assertEqual(self.problem.status, 'completed')

        system_msg = Message.objects.filter(problem=self.problem).last()
        self.assertIsNotNone(system_msg)
        self.assertTrue(system_msg.content.startswith("SYSTEM:"))

        dev_notif = Notification.objects.filter(user=self.developer).first()
        self.assertIsNotNone(dev_notif)
        self.assertIn("auto-released", dev_notif.message)


class MilestoneGitHubSyncTestCase(TestCase):
    def setUp(self):
        self.poster = User.objects.create_user(username='ms_poster', password='pass123!', role='poster')
        self.developer = User.objects.create_user(username='ms_dev', password='pass123!', role='developer')
        self.problem = Problem.objects.create(
            title='Milestone Project', category='Other', description='d',
            poster=self.poster, assigned_developer=self.developer, status='assigned',
        )
        self.milestone = Milestone.objects.create(
            problem=self.problem, title='Phase 1', percentage_weight=decimal.Decimal('50.00'),
        )

    def test_repo_url_format_validation(self):
        owner, repo = parse_owner_repo('https://github.com/nanabaahnyan/AfriSolve')
        self.assertEqual((owner, repo), ('nanabaahnyan', 'AfriSolve'))
        with self.assertRaises(GitHubSyncError):
            parse_owner_repo('not-a-url')
        with self.assertRaises(GitHubSyncError):
            parse_owner_repo('https://gitlab.com/owner/repo')

    def test_submit_requires_github_repo_url(self):
        c = Client()
        c.login(username='ms_dev', password='pass123!')
        response = c.post(f'/problems/{self.problem.pk}/milestones/submit/', {
            'milestone_id': self.milestone.id, 'note': 'done',
        })
        self.milestone.refresh_from_db()
        self.assertEqual(self.milestone.status, 'pending')  # rejected, no repo url given
        self.assertEqual(response.status_code, 302)

        response = c.post(f'/problems/{self.problem.pk}/milestones/submit/', {
            'milestone_id': self.milestone.id, 'note': 'done',
            'github_repo_url': 'https://github.com/nanabaahnyan/AfriSolve',
        })
        self.milestone.refresh_from_db()
        self.problem.refresh_from_db()
        self.assertEqual(self.milestone.status, 'submitted')
        self.assertEqual(self.problem.github_repo_url, 'https://github.com/nanabaahnyan/AfriSolve')

    def test_submit_succeeds_even_if_github_sync_fails(self):
        """GitHub sync is triggered at submit time now (the developer's own
        progress update), not at confirm time — submitting must still
        succeed even if the sync can't be enqueued."""
        c = Client()
        c.login(username='ms_dev', password='pass123!')
        with patch('problems.tasks.sync_milestone_github_task.delay', side_effect=RuntimeError("no broker")):
            response = c.post(f'/problems/{self.problem.pk}/milestones/submit/', {
                'milestone_id': self.milestone.id, 'note': 'done',
                'github_repo_url': 'https://github.com/nanabaahnyan/AfriSolve',
            })
        self.assertEqual(response.status_code, 302)  # submit itself succeeds
        self.milestone.refresh_from_db()
        self.assertEqual(self.milestone.status, 'submitted')
        self.assertEqual(self.milestone.github_sync_status, 'failed')

        # Confirming afterward proceeds cleanly and doesn't touch GitHub sync again.
        poster_c = Client()
        poster_c.login(username='ms_poster', password='pass123!')
        response = poster_c.post(f'/problems/{self.problem.pk}/milestones/confirm/', {
            'milestone_id': self.milestone.id,
        })
        self.assertEqual(response.status_code, 302)
        self.milestone.refresh_from_db()
        self.assertEqual(self.milestone.status, 'confirmed')

    def test_submit_triggers_github_sync_not_confirm(self):
        c = Client()
        c.login(username='ms_dev', password='pass123!')
        with patch('problems.tasks.sync_milestone_github_task.delay') as mock_delay:
            c.post(f'/problems/{self.problem.pk}/milestones/submit/', {
                'milestone_id': self.milestone.id,
                'github_repo_url': 'https://github.com/nanabaahnyan/AfriSolve',
            })
        mock_delay.assert_called_once_with(self.milestone.id)

    def test_zero_weight_milestone_auto_confirms_on_submit(self):
        """A 0%-weight milestone (e.g. the auto-created kickoff checkpoint)
        carries no payment, so it's confirmed automatically on submission —
        no poster/admin review step needed."""
        kickoff = Milestone.objects.create(
            problem=self.problem, title='Kickoff', percentage_weight=decimal.Decimal('0.00'), order=0,
        )
        c = Client()
        c.login(username='ms_dev', password='pass123!')
        with patch('problems.tasks.sync_milestone_github_task.delay'):
            response = c.post(f'/problems/{self.problem.pk}/milestones/submit/', {
                'milestone_id': kickoff.id,
                'github_repo_url': 'https://github.com/nanabaahnyan/AfriSolve',
            })
        self.assertEqual(response.status_code, 302)
        kickoff.refresh_from_db()
        self.assertEqual(kickoff.status, 'confirmed')

    def test_admin_retry_requeues_sync(self):
        self.milestone.github_sync_status = 'failed'
        self.milestone.github_sync_error = 'boom'
        self.milestone.save()

        admin = User.objects.create_user(username='ms_admin', password='pass123!', role='admin', is_staff=True)
        c = Client()
        c.login(username='ms_admin', password='pass123!')
        with patch('problems.tasks.sync_milestone_github_task.delay') as mock_delay:
            response = c.post(f'/problems/admin/github-sync/{self.milestone.id}/retry/')
        mock_delay.assert_called_once_with(self.milestone.id)
        self.assertEqual(response.status_code, 302)
