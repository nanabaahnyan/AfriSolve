"""
Full destructive reseed of AfriSolve Hub, requested by the user:
  - Wipes every user/problem/team/escrow/message/notification.
  - Creates 1 admin (the user's own real account), 5 posters, 24 developers.
  - Forms 3 teams from the developers; the rest stay solo.
  - Runs several projects through the REAL system pipeline: apply -> approve
    -> escrow propose/agree/fund -> milestone submit/confirm -> GitHub sync
    -> escrow release -> chat -> notifications/email -> agreement PDF.
  - Demonstrates the new "must finish current project before starting
    another" rule (solo and team independently).

Run standalone (NOT against a live runserver, to avoid SQLite lock
contention): `pipenv run python -u seed_full_system.py`
"""
import os
import sys
import decimal
import random

sys.path.insert(0, r'D:\Programming Projects\AfriSolve')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'AfriSolve.settings')
import django
django.setup()

from django.test import Client
from django.test import RequestFactory
from django.utils import timezone

from users.models import CustomUser
from problems.models import (
    Problem, Application, Message, Escrow, EscrowTransaction, Milestone,
)
from teams.models import Team, TeamMembership, TeamInvitation
from notifications.models import Notification
from teams.views import _create_team_with_invites, accept_invite
from problems.paystack import resolve_account_number, create_transfer_recipient, PayoutSetupError

DEMO_REPO_URL = "https://github.com/nanabaahnyan/AfriSolve"
PASSWORD = "Passw0rd!2026"

def log(msg):
    print(msg, flush=True)


# ──────────────────────────────────────────────
# Phase 0: wipe everything
# ──────────────────────────────────────────────
log("=== Phase 0: wiping existing data ===")
counts_before = {
    'users': CustomUser.objects.count(),
    'problems': Problem.objects.count(),
    'teams': Team.objects.count(),
}
log(f"Before: {counts_before}")

Problem.objects.all().delete()          # cascades Escrow/Milestone/Message/Application/EscrowTransaction
Team.objects.all().delete()             # cascades TeamMembership/TeamInvitation
Notification.objects.all().delete()
CustomUser.objects.all().delete()

log(f"After wipe: users={CustomUser.objects.count()} problems={Problem.objects.count()} "
    f"teams={Team.objects.count()} notifications={Notification.objects.count()}")


# ──────────────────────────────────────────────
# Phase 1: create users
# ──────────────────────────────────────────────
log("\n=== Phase 1: creating users ===")

admin = CustomUser.objects.create_superuser(
    username="admin", email="kooeze12321@gmail.com", password="Nanaba123@_#",
    first_name="Ezekiel", last_name="Baah",
)
admin.role = 'admin'
admin.is_verified = True
admin.verified_at = timezone.now()
admin.save()
log(f"Admin created: {admin.username} <{admin.email}>")

POSTER_NAMES = [
    ("Kwame", "Owusu"), ("Abena", "Mensah"), ("Kofi", "Asante"),
    ("Ama", "Boateng"), ("Yaw", "Darko"),
]
DEVELOPER_NAMES = [
    ("Kwabena", "Adjei"), ("Akua", "Frimpong"), ("Kwesi", "Appiah"),
    ("Efua", "Osei"), ("Kwaku", "Amoah"), ("Adjoa", "Agyeman"),
    ("Yaw", "Nkrumah"), ("Akosua", "Aidoo"), ("Kojo", "Sarpong"),
    ("Afia", "Danso"), ("Kwadwo", "Bonsu"), ("Esi", "Twum"),
    ("Kwamena", "Yeboah"), ("Abenaa", "Kusi"), ("Fiifi", "Oduro"),
    ("Adwoa", "Antwi"), ("Kwabena", "Baffour"), ("Akorfa", "Tetteh"),
    ("Nana", "Ofori"), ("Serwaa", "Gyasi"), ("Kwesi", "Amankwah"),
    ("Abla", "Quaye"), ("Yaw", "Otieno"), ("Enam", "Kumi"),
]

posters = []
for i, (first, last) in enumerate(POSTER_NAMES, start=1):
    u = CustomUser.objects.create_user(
        username=f"poster_{last.lower()}", email=f"{first.lower()}.{last.lower()}@example.com",
        password=PASSWORD, first_name=first, last_name=last, role='poster',
    )
    u.is_verified = True
    u.verified_at = timezone.now()
    u.save()
    posters.append(u)
log(f"Created {len(posters)} posters.")

developers = []
for i, (first, last) in enumerate(DEVELOPER_NAMES, start=1):
    u = CustomUser.objects.create_user(
        username=f"dev_{last.lower()}{i}", email=f"{first.lower()}.{last.lower()}{i}@example.com",
        password=PASSWORD, first_name=first, last_name=last, role='developer',
    )
    u.is_verified = True
    u.verified_at = timezone.now()
    u.save()
    developers.append(u)
log(f"Created {len(developers)} developers.")


# ──────────────────────────────────────────────
# Phase 2: real Paystack payout setup for developers
# (real resolve_account_number + create_transfer_recipient calls)
# ──────────────────────────────────────────────
log("\n=== Phase 2: setting up real Paystack payout recipients for developers ===")
MOBILE_PROVIDERS = [("MTN", "MTN"), ("VOD", "Vodafone"), ("ATL", "AirtelTigo")]
payout_ok = 0
payout_failed = 0
for idx, dev in enumerate(developers):
    provider_code, provider_name = MOBILE_PROVIDERS[idx % 3]
    account_number = f"024{1000000 + idx * 7 % 8999999:07d}"
    try:
        resolved_name = resolve_account_number(account_number, provider_code)
        account_name = resolved_name or dev.get_full_name() or dev.username
        recipient_code = create_transfer_recipient(account_name, account_number, provider_code, 'mobile_money')
        dev.payout_method = 'mobile_money'
        dev.payout_provider_code = provider_code
        dev.payout_provider_name = provider_name
        dev.payout_account_number = account_number
        dev.payout_account_name = account_name
        dev.paystack_recipient_code = recipient_code
        dev.payout_verified_at = timezone.now()
        dev.save()
        payout_ok += 1
    except PayoutSetupError as exc:
        log(f"  payout setup failed for {dev.username}: {exc}")
        payout_failed += 1
log(f"Payout details set for {payout_ok} developers ({payout_failed} failed).")


# ──────────────────────────────────────────────
# Phase 3: form 3 teams (real invite -> accept flow)
# ──────────────────────────────────────────────
log("\n=== Phase 3: forming teams ===")
rf = RequestFactory()

def fake_request():
    req = rf.post('/teams/create/')
    return req

teams_plan = [
    ("Accra Innovators", developers[0], [developers[1].username, developers[2].username], "Full-stack web crew based in Accra."),
    ("Kumasi Builders", developers[3], [developers[4].username, developers[5].username, developers[6].username], "Mobile-first product team out of Kumasi."),
    ("Tamale Devs", developers[7], [developers[8].username, developers[9].username], "Data & backend specialists."),
]

created_teams = []
for name, leader, member_usernames, description in teams_plan:
    team, error = _create_team_with_invites(fake_request(), leader, name, description, member_usernames)
    if error:
        log(f"  Team '{name}' failed: {error}")
        continue
    log(f"  Team '{name}' created (leader={leader.username}), inviting: {member_usernames}")
    for invitation in team.invitations.filter(status='pending'):
        ok, err = accept_invite(invitation)
        log(f"    {invitation.invitee.username} accept -> {ok} {err or ''}")
    team.refresh_from_db()
    log(f"  Team '{name}' status: {team.status}, members: {team.active_member_count()}")
    created_teams.append(team)

solo_developers = [d for d in developers if not TeamMembership.objects.filter(team__status='active', developer=d).exists()]
log(f"Solo developers remaining (not in any active team): {len(solo_developers)}")


# ──────────────────────────────────────────────
# Phase 4: post problems
# ──────────────────────────────────────────────
log("\n=== Phase 4: posting problems ===")

PROBLEM_TEMPLATES = [
    ("Clinic Appointment Booking Platform", "Health & Environment", "Accra",
     "A digital booking system so patients at community clinics can reserve appointment slots online instead of queueing from dawn.", 8500),
    ("Farmer-to-Market Produce Tracker", "Agriculture", "Kumasi",
     "Track fresh produce from smallholder farms to city markets, cutting post-harvest losses with real-time logistics visibility.", 12000),
    ("School Fee Mobile Money Portal", "Education & Transport", "Tamale",
     "Lets parents pay school fees via mobile money and gives head teachers a live reconciliation dashboard.", 9500),
    ("Local Artisan Marketplace", "Commerce", "Accra",
     "An online storefront network for local artisans to list and sell handmade goods directly to buyers.", 7000),
    ("Water Quality Reporting App", "Health & Environment", "Cape Coast",
     "Community members report borehole/well water quality issues directly to the local water authority.", 6500),
    ("Trotro Route Tracker", "Education & Transport", "Accra",
     "Crowdsourced live tracking of trotro routes and fares to help commuters plan trips.", 11000),
    ("Cassava Yield Prediction Tool", "Agriculture", "Kumasi",
     "Uses historical rainfall and soil data to help cassava farmers predict yield and plan harvests.", 9000),
    ("Community Recycling Rewards App", "Health & Environment", "Takoradi",
     "Rewards households with airtime credit for dropping off sorted recyclables at collection points.", 5000),
    ("SME Inventory & Invoicing Tool", "Commerce", "Kumasi",
     "Lightweight inventory and invoicing web app tailored for small Ghanaian retail shops.", 8000),
    ("Rural Clinic Telemedicine Portal", "Health & Environment", "Tamale",
     "Video consultation portal connecting rural clinics to specialist doctors in regional hospitals.", 15000),
    ("Public Library Digital Catalogue", "Education & Transport", "Accra",
     "Searchable online catalogue and reservation system for public library branches.", 4500),
    ("Neighborhood Watch Alert App", "Health & Environment", "Accra",
     "Lets registered residents broadcast safety alerts to their immediate neighborhood.", 6000),
    ("Open-Data Budget Tracker", "Commerce", "Accra",
     "Visualizes local assembly budget allocations and spending for public accountability.", 7500),
    ("Rule-Demo: Portfolio Website Builder", "Commerce", "Accra",
     "A drag-and-drop portfolio site builder aimed at freelancers — used to demo the one-active-project rule.", 3000),
]

problems = []
problem_budgets = {}
for i, (title, category, location, description, budget) in enumerate(PROBLEM_TEMPLATES):
    poster = posters[i % len(posters)]
    p = Problem.objects.create(
        title=title, category=category, location=location, description=description,
        business_impact="Strong potential for recurring revenue via subscription or transaction fees.",
        budget=None, poster=poster, status='open',
    )
    problems.append(p)
    problem_budgets[p.pk] = decimal.Decimal(budget)
log(f"Posted {len(problems)} problems.")


# ──────────────────────────────────────────────
# Phase 5: assign the 3 team problems
# ──────────────────────────────────────────────
log("\n=== Phase 5: team applications + approvals ===")
client = Client()

def approve_application(app):
    client.force_login(admin)
    resp = client.patch(
        f'/api/problems/applications/{app.pk}/respond/', {'action': 'approve'},
        content_type='application/json',
    )
    return resp

def apply_as(user, problem, team=None):
    client.force_login(user)
    data = {'estimated_duration': '4 weeks', 'message': 'We would love to take this on.'}
    if team:
        data['team_id'] = str(team.pk)
    resp = client.post(f'/problems/{problem.pk}/', data)
    return resp

team_problem_map = list(zip(created_teams, problems[0:3]))
for team, problem in team_problem_map:
    apply_as(team.leader, problem, team=team)
    app = Application.objects.filter(problem=problem, team=team).first()
    if not app:
        log(f"  Team '{team.name}' application to '{problem.title}' FAILED to create.")
        continue
    resp = approve_application(app)
    problem.refresh_from_db()
    log(f"  Team '{team.name}' -> '{problem.title}': approve status={resp.status_code}, "
        f"problem.status={problem.status}, assigned_developer={problem.assigned_developer}")


# ──────────────────────────────────────────────
# Phase 6: assign 8 solo-developer problems
# ──────────────────────────────────────────────
log("\n=== Phase 6: solo developer applications + approvals ===")
solo_pool = list(solo_developers)
random.Random(42).shuffle(solo_pool)
solo_assignment_map = list(zip(solo_pool[:8], problems[3:11]))

for dev, problem in solo_assignment_map:
    apply_as(dev, problem)
    app = Application.objects.filter(problem=problem, developer=dev, team__isnull=True).first()
    if not app:
        log(f"  {dev.username} application to '{problem.title}' FAILED to create.")
        continue
    resp = approve_application(app)
    problem.refresh_from_db()
    log(f"  {dev.username} -> '{problem.title}': approve status={resp.status_code}, problem.status={problem.status}")


# ──────────────────────────────────────────────
# Phase 7: run the full lifecycle (escrow, milestones, chat, releases)
# for every assigned project
# ──────────────────────────────────────────────
log("\n=== Phase 7: escrow + milestones + chat for every assigned project ===")

def propose_escrow(problem, agreed_cost, funding_percent):
    client.force_login(admin)
    resp = client.post(
        f'/api/problems/{problem.pk}/escrow/propose/',
        {'agreed_cost': str(agreed_cost), 'funding_percent_choice': funding_percent},
        content_type='application/json',
    )
    return resp

def agree_escrow(escrow_id, user):
    client.force_login(user)
    resp = client.patch(f'/api/problems/escrow/{escrow_id}/agree/', {}, content_type='application/json')
    return resp

def simulate_deposit(escrow, tx_type='deposit'):
    """Mirrors EscrowVerifyPaymentView's post-verification effect exactly,
    without hitting Paystack's real /verify endpoint (that requires an
    actual completed browser checkout, which can't be scripted)."""
    amount = escrow.full_deposit_amount() if tx_type == 'deposit' else escrow.topup_amount()
    if amount <= 0:
        return
    ref = f"seed_sim_{escrow.problem_id}_{tx_type}_{int(timezone.now().timestamp())}"
    EscrowTransaction.objects.create(escrow=escrow, type=tx_type, amount=amount, paystack_reference=ref, status='success')
    escrow.status = 'funded'
    escrow.save()
    problem = escrow.problem
    if tx_type == 'deposit':
        problem.status = 'assigned'
        problem.save()
    Message.objects.create(
        problem=problem, sender=problem.poster,
        content=f"SYSTEM: Poster funded escrow with {amount} GHS (simulated Paystack deposit — real card checkout can't be scripted).",
    )
    if tx_type == 'topup':
        from problems.escrow_engine import attempt_pending_topup_releases
        attempt_pending_topup_releases(escrow)
        escrow.refresh_from_db()

def submit_milestone(problem, milestone, actor, note):
    client.force_login(actor)
    resp = client.post(f'/problems/{problem.pk}/milestones/submit/', {
        'milestone_id': milestone.pk, 'note': note, 'github_repo_url': DEMO_REPO_URL,
    })
    return resp

def confirm_milestone(problem, milestone, actor):
    client.force_login(actor)
    resp = client.post(f'/problems/{problem.pk}/milestones/confirm/', {'milestone_id': milestone.pk})
    return resp

def propose_milestone(problem, actor, title, weight, note):
    client.force_login(actor)
    resp = client.post(f'/problems/{problem.pk}/milestones/propose/', {
        'title': title, 'percentage_weight': str(weight), 'note': note,
        'github_repo_url': DEMO_REPO_URL,
    })
    return resp

def chat(problem, sender, content):
    Message.objects.create(problem=problem, sender=sender, content=content)


CHAT_LINES = [
    "Thanks for the detailed brief — starting on the initial setup now.",
    "Quick question: any preference on the color scheme for the UI?",
    "Sounds good, I'll go with the brand colors from your logo.",
    "Pushed the first commit — repo link is in the milestone submission.",
    "Looks great so far, really happy with the progress!",
]

assigned_problems = [p for t, p in team_problem_map] + [p for d, p in solo_assignment_map]

for problem in assigned_problems:
    problem.refresh_from_db()
    dev_or_lead = problem.assigned_developer
    log(f"\n-- {problem.title} (assigned to {dev_or_lead.username}) --")

    # Chat exchange
    chat(problem, problem.poster, CHAT_LINES[0])
    chat(problem, dev_or_lead, CHAT_LINES[1])
    chat(problem, problem.poster, CHAT_LINES[2])

    # Kickoff milestone (auto-created on approval) — submit it, which
    # auto-confirms (0% weight) and triggers real GitHub fork sync.
    kickoff = problem.milestones.filter(percentage_weight=0).first()
    if kickoff:
        resp = submit_milestone(problem, kickoff, dev_or_lead, "Repository set up and ready.")
        kickoff.refresh_from_db()
        log(f"  Kickoff milestone submit -> status={kickoff.status}, github_sync={kickoff.github_sync_status}")

    chat(problem, dev_or_lead, CHAT_LINES[3])

    # Escrow: alternate between 70% and 100% funding to demo both paths.
    funding_percent = 70 if problems.index(problem) % 2 == 0 else 100
    agreed_cost = problem_budgets[problem.pk]
    escrow_resp = propose_escrow(problem, agreed_cost, funding_percent)
    escrow = Escrow.objects.filter(problem=problem).first()
    if not escrow:
        log(f"  Escrow propose FAILED (status={escrow_resp.status_code}): {escrow_resp.content[:200]}")
        continue
    log(f"  Escrow proposed: {agreed_cost} GHS @ {funding_percent}% upfront (propose status={escrow_resp.status_code})")

    team = None
    for t, p in team_problem_map:
        if p.pk == problem.pk:
            team = t
    dev_party = team.leader if team else dev_or_lead

    agree_escrow(escrow.pk, problem.poster)
    agree_escrow(escrow.pk, dev_party)
    escrow.refresh_from_db()
    log(f"  Escrow agreed: poster_agreed={escrow.poster_agreed}, developer_agreed={escrow.developer_agreed}")

    simulate_deposit(escrow, tx_type='deposit')
    escrow.refresh_from_db()
    log(f"  Escrow funded (simulated): status={escrow.status}, amount_funded={escrow.amount_funded}")

    # Weighted milestones summing to 100%, split 80/20. On a 70%-funded
    # escrow the first (80%) milestone deliberately exceeds what's
    # available, so it lands in 'awaiting_topup' and genuinely exercises
    # the funds-availability gate before the top-up retries it (which then
    # hits the real Paystack transfer layer, same as the 100%-funded case).
    resp1 = propose_milestone(problem, dev_or_lead, "Core feature build", 80, "Core functionality implemented and tested.")
    resp2 = propose_milestone(problem, dev_or_lead, "Polish, QA and handover", 20, "Final polish, bug fixes, and handover docs.")
    weighted = list(problem.milestones.filter(percentage_weight__gt=0).order_by('order'))
    log(f"  Proposed {len(weighted)} weighted milestones (submit1={resp1.status_code}, submit2={resp2.status_code})")

    chat(problem, dev_or_lead, CHAT_LINES[4])

    for m in weighted:
        confirm_resp = confirm_milestone(problem, m, problem.poster)
        m.refresh_from_db()
        log(f"  Confirm '{m.title}' ({m.percentage_weight}%) -> status={m.status} (http={confirm_resp.status_code})")
        if m.status == 'awaiting_topup':
            escrow.refresh_from_db()
            simulate_deposit(escrow, tx_type='topup')
            m.refresh_from_db()
            log(f"    after top-up -> status={m.status}")

    escrow.refresh_from_db()
    problem.refresh_from_db()
    log(f"  Final: escrow.status={escrow.status}, problem.status={problem.status}")

    # Real Escrow Agreement PDF generation (FR-25) for one representative project.
    if problem is assigned_problems[0]:
        from problems.agreement import render_agreement_pdf
        pdf_bytes = render_agreement_pdf(escrow)
        log(f"  Generated real Escrow Agreement PDF: {len(pdf_bytes)} bytes")


# ──────────────────────────────────────────────
# Phase 8: demonstrate "must finish current project before starting
# another" — for both a solo developer and a team.
# ──────────────────────────────────────────────
log("\n=== Phase 8: demonstrating the one-active-project-at-a-time rule ===")

rule_demo_problem = problems[11]   # "Rule-Demo: Portfolio Website Builder" — still open
still_open_problem = problems[12]  # left genuinely unassigned/open
log(f"Reserved as still-OPEN listings: '{rule_demo_problem.title}', '{still_open_problem.title}'")

demo_dev, demo_active_problem = solo_assignment_map[0]
log(f"\n-- Solo rule demo: {demo_dev.username} is active on '{demo_active_problem.title}' --")

before_count = Application.objects.filter(problem=rule_demo_problem, developer=demo_dev).count()
apply_as(demo_dev, rule_demo_problem)
after_count = Application.objects.filter(problem=rule_demo_problem, developer=demo_dev).count()
log(f"  Attempt to apply to a 2nd project while active: application created? {after_count > before_count} "
    f"(expected False — should be BLOCKED)")

demo_active_problem.status = 'completed'
demo_active_problem.save(update_fields=['status'])
log(f"  Marking '{demo_active_problem.title}' completed (admin override — real fund release is blocked by "
    f"the still-unresolved Paystack starter-business restriction discussed earlier this session, so no "
    f"seeded project can reach 'completed' via a genuinely successful transfer right now).")

apply_as(demo_dev, rule_demo_problem)
app2 = Application.objects.filter(problem=rule_demo_problem, developer=demo_dev, team__isnull=True).first()
log(f"  Retry after completion: application created? {bool(app2)} (expected True)")
if app2:
    resp = approve_application(app2)
    rule_demo_problem.refresh_from_db()
    log(f"  Approved -> problem.status={rule_demo_problem.status}, assigned_developer={rule_demo_problem.assigned_developer}")

demo_team = created_teams[0]
log(f"\n-- Team rule demo: '{demo_team.name}' is active on '{team_problem_map[0][1].title}' --")
before = Application.objects.filter(problem=still_open_problem, team=demo_team).count()
apply_as(demo_team.leader, still_open_problem, team=demo_team)
after = Application.objects.filter(problem=still_open_problem, team=demo_team).count()
log(f"  Team attempts a 2nd project while active: application created? {after > before} (expected False — blocked)")
log(f"  '{still_open_problem.title}' stays genuinely OPEN on the public board.")


# ──────────────────────────────────────────────
# Final report
# ──────────────────────────────────────────────
log("\n=== FINAL COUNTS ===")
log(f"Users: {CustomUser.objects.count()} (admin=1, posters={CustomUser.objects.filter(role='poster').count()}, "
    f"developers={CustomUser.objects.filter(role='developer').count()})")
log(f"Teams: {Team.objects.count()} (active={Team.objects.filter(status='active').count()})")
log(f"Problems: {Problem.objects.count()} "
    f"(open={Problem.objects.filter(status='open').count()}, "
    f"assigned={Problem.objects.filter(status='assigned').count()}, "
    f"completed={Problem.objects.filter(status='completed').count()})")
log(f"Applications: {Application.objects.count()} "
    f"(approved={Application.objects.filter(status='approved').count()}, "
    f"pending={Application.objects.filter(status='pending').count()})")
log(f"Escrows: {Escrow.objects.count()}")
for e in Escrow.objects.select_related('problem').all():
    log(f"  - {e.problem.title}: status={e.status}, funded={e.amount_funded}, released={e.amount_released}")
log(f"Milestones: {Milestone.objects.count()} — by status:")
from django.db.models import Count
for row in Milestone.objects.values('status').annotate(n=Count('id')).order_by('-n'):
    log(f"  - {row['status']}: {row['n']}")
log(f"Messages: {Message.objects.count()}")
log(f"Notifications: {Notification.objects.count()}")
log("\nSeed complete.")
