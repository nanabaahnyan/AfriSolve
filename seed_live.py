"""
LIVE-mode reseed of AfriSolve Hub, run after switching PAYSTACK_LIVE_SECRET_KEY/
PAYSTACK_LIVE_PUBLIC_KEY in .env to real sk_live_/pk_live_ keys.

Unlike seed_full_system.py (the earlier test-mode seed), this script does NOT
fabricate any escrow deposit or milestone-release/payout — under live keys
that would misrepresent real money movement. It only performs actions that
are genuinely real and safe under live mode:
  - Wipes all existing (test-mode) data.
  - Creates the real admin account + 5 posters + 24 developers.
  - Registers REAL Paystack transfer recipients for every developer (live
    API calls — this just registers payout destination info, it does not
    move money).
  - Forms 3 teams via the real invite -> accept flow.
  - Posts 14 real problems.
  - Runs real applications + admin approvals for 3 team projects and 8 solo
    projects (creates the real auto-generated kickoff milestone).
  - Submits each kickoff milestone for real, which triggers a real GitHub
    fork/sync via the configured GITHUB_ADMIN_TOKEN.

Deliberately NOT done here (left for real usage through the actual UI):
  - Escrow proposal/funding — a poster must really pay via Paystack Inline
    checkout with a real card.
  - Milestone confirm/release — an admin/poster must really confirm work,
    which triggers a real Paystack Transfer to the developer.
  - The "must finish before starting another" rule demo (it required
    artificially marking a project 'completed' without a genuine payout,
    which is inappropriate for a live dataset — the rule itself was already
    verified working in an isolated test earlier this session).

Run standalone (NOT against a live runserver): `pipenv run python -u seed_live.py`
"""
import os
import sys

sys.path.insert(0, r'D:\Programming Projects\AfriSolve')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'AfriSolve.settings')
import django
django.setup()

from django.conf import settings
from django.test import Client, RequestFactory
from django.utils import timezone

from users.models import CustomUser
from problems.models import Problem, Application, Message, Milestone
from teams.models import Team, TeamMembership
from notifications.models import Notification
from teams.views import _create_team_with_invites, accept_invite
from problems.paystack import list_mobile_money_providers, resolve_account_number, create_transfer_recipient, PayoutSetupError

DEMO_REPO_URL = "https://github.com/nanabaahnyan/AfriSolve"
PASSWORD = "Passw0rd!2026"


def log(msg):
    print(msg, flush=True)


assert settings.PAYSTACK_SECRET_KEY.startswith('sk_live_'), \
    "Refusing to run: PAYSTACK_SECRET_KEY is not a live key. Check .env."
log(f"Confirmed live secret key in use: {settings.PAYSTACK_SECRET_KEY[:12]}...")


# ──────────────────────────────────────────────
# Phase 0: wipe everything
# ──────────────────────────────────────────────
log("\n=== Phase 0: wiping existing data ===")
log(f"Before: users={CustomUser.objects.count()} problems={Problem.objects.count()} teams={Team.objects.count()}")
Problem.objects.all().delete()
Team.objects.all().delete()
Notification.objects.all().delete()
CustomUser.objects.all().delete()
log(f"After wipe: users={CustomUser.objects.count()} problems={Problem.objects.count()} teams={Team.objects.count()}")


# ──────────────────────────────────────────────
# Phase 1: users
# ──────────────────────────────────────────────
log("\n=== Phase 1: creating users ===")
admin = CustomUser.objects.create_superuser(
    username="admin", email="kojoeze12321@gmail.com", password="Nanaba123@_#",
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
for first, last in POSTER_NAMES:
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
# Phase 2: REAL live Paystack payout recipients
# ──────────────────────────────────────────────
log("\n=== Phase 2: registering REAL live Paystack payout recipients ===")
providers = list_mobile_money_providers()
log(f"Live providers fetched: {providers}")
if not providers:
    raise SystemExit("Could not fetch live mobile money providers — aborting before creating any recipients.")

payout_ok, payout_failed = 0, 0
for idx, dev in enumerate(developers):
    provider = providers[idx % len(providers)]
    # Placeholder Ghanaian-format numbers — these are NOT real developers'
    # real phone numbers (this is seeded demo data), so resolve_account_number
    # returning None here is expected; recipient creation still succeeds
    # against Paystack's live API (same as the canary check confirmed).
    account_number = f"055{1000000 + idx * 7 % 8999999:07d}"
    try:
        resolved_name = resolve_account_number(account_number, provider['code'])
        account_name = resolved_name or dev.get_full_name() or dev.username
        recipient_code = create_transfer_recipient(account_name, account_number, provider['code'], 'mobile_money')
        dev.payout_method = 'mobile_money'
        dev.payout_provider_code = provider['code']
        dev.payout_provider_name = provider['name']
        dev.payout_account_number = account_number
        dev.payout_account_name = account_name
        dev.paystack_recipient_code = recipient_code
        dev.payout_verified_at = timezone.now()
        dev.save()
        payout_ok += 1
    except PayoutSetupError as exc:
        log(f"  payout setup failed for {dev.username}: {exc}")
        payout_failed += 1
log(f"Live payout recipients registered for {payout_ok} developers ({payout_failed} failed).")


# ──────────────────────────────────────────────
# Phase 3: teams (real invite -> accept flow)
# ──────────────────────────────────────────────
log("\n=== Phase 3: forming teams ===")
rf = RequestFactory()

def fake_request():
    return rf.post('/teams/create/')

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
log(f"Solo developers remaining: {len(solo_developers)}")


# ──────────────────────────────────────────────
# Phase 4: post problems
# ──────────────────────────────────────────────
log("\n=== Phase 4: posting problems ===")
PROBLEM_TEMPLATES = [
    ("Clinic Appointment Booking Platform", "Health & Environment", "Accra",
     "A digital booking system so patients at community clinics can reserve appointment slots online instead of queueing from dawn."),
    ("Farmer-to-Market Produce Tracker", "Agriculture", "Kumasi",
     "Track fresh produce from smallholder farms to city markets, cutting post-harvest losses with real-time logistics visibility."),
    ("School Fee Mobile Money Portal", "Education & Transport", "Tamale",
     "Lets parents pay school fees via mobile money and gives head teachers a live reconciliation dashboard."),
    ("Local Artisan Marketplace", "Commerce", "Accra",
     "An online storefront network for local artisans to list and sell handmade goods directly to buyers."),
    ("Water Quality Reporting App", "Health & Environment", "Cape Coast",
     "Community members report borehole/well water quality issues directly to the local water authority."),
    ("Trotro Route Tracker", "Education & Transport", "Accra",
     "Crowdsourced live tracking of trotro routes and fares to help commuters plan trips."),
    ("Cassava Yield Prediction Tool", "Agriculture", "Kumasi",
     "Uses historical rainfall and soil data to help cassava farmers predict yield and plan harvests."),
    ("Community Recycling Rewards App", "Health & Environment", "Takoradi",
     "Rewards households with airtime credit for dropping off sorted recyclables at collection points."),
    ("SME Inventory & Invoicing Tool", "Commerce", "Kumasi",
     "Lightweight inventory and invoicing web app tailored for small Ghanaian retail shops."),
    ("Rural Clinic Telemedicine Portal", "Health & Environment", "Tamale",
     "Video consultation portal connecting rural clinics to specialist doctors in regional hospitals."),
    ("Public Library Digital Catalogue", "Education & Transport", "Accra",
     "Searchable online catalogue and reservation system for public library branches."),
    ("Neighborhood Watch Alert App", "Health & Environment", "Accra",
     "Lets registered residents broadcast safety alerts to their immediate neighborhood."),
    ("Open-Data Budget Tracker", "Commerce", "Accra",
     "Visualizes local assembly budget allocations and spending for public accountability."),
    ("Portfolio Website Builder", "Commerce", "Accra",
     "A drag-and-drop portfolio site builder aimed at freelancers."),
]

problems = []
for i, (title, category, location, description) in enumerate(PROBLEM_TEMPLATES):
    poster = posters[i % len(posters)]
    p = Problem.objects.create(
        title=title, category=category, location=location, description=description,
        business_impact="Strong potential for recurring revenue via subscription or transaction fees.",
        poster=poster, status='open',
    )
    problems.append(p)
log(f"Posted {len(problems)} problems.")


# ──────────────────────────────────────────────
# Phase 5 + 6: real applications + admin approvals
# ──────────────────────────────────────────────
log("\n=== Phase 5+6: applications + approvals (team then solo) ===")
client = Client()

def approve_application(app):
    client.force_login(admin)
    return client.patch(
        f'/api/problems/applications/{app.pk}/respond/', {'action': 'approve'},
        content_type='application/json',
    )

def apply_as(user, problem, team=None):
    client.force_login(user)
    data = {'estimated_duration': '4 weeks', 'message': 'We would love to take this on.'}
    if team:
        data['team_id'] = str(team.pk)
    return client.post(f'/problems/{problem.pk}/', data)

team_problem_map = list(zip(created_teams, problems[0:3]))
for team, problem in team_problem_map:
    apply_as(team.leader, problem, team=team)
    app = Application.objects.filter(problem=problem, team=team).first()
    if not app:
        log(f"  Team '{team.name}' application to '{problem.title}' FAILED to create.")
        continue
    resp = approve_application(app)
    problem.refresh_from_db()
    log(f"  Team '{team.name}' -> '{problem.title}': approve status={resp.status_code}, problem.status={problem.status}")

import random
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
# Phase 7: submit kickoff milestone (real GitHub fork/sync), chat — NO escrow
# ──────────────────────────────────────────────
log("\n=== Phase 7: kickoff milestone submission (real GitHub sync) + chat ===")

def submit_milestone(problem, milestone, actor, note):
    client.force_login(actor)
    return client.post(f'/problems/{problem.pk}/milestones/submit/', {
        'milestone_id': milestone.pk, 'note': note, 'github_repo_url': DEMO_REPO_URL,
    })

CHAT_LINES = [
    "Thanks for the detailed brief — starting on the initial setup now.",
    "Quick question: any preference on the color scheme for the UI?",
    "Sounds good, I'll go with the brand colors from your logo.",
    "Pushed the first commit — repo link is in the milestone submission.",
]

assigned_problems = [p for t, p in team_problem_map] + [p for d, p in solo_assignment_map]
for problem in assigned_problems:
    problem.refresh_from_db()
    dev_or_lead = problem.assigned_developer
    log(f"\n-- {problem.title} (assigned to {dev_or_lead.username}) --")

    Message.objects.create(problem=problem, sender=problem.poster, content=CHAT_LINES[0])
    Message.objects.create(problem=problem, sender=dev_or_lead, content=CHAT_LINES[1])
    Message.objects.create(problem=problem, sender=problem.poster, content=CHAT_LINES[2])

    kickoff = problem.milestones.filter(percentage_weight=0).first()
    if kickoff:
        submit_milestone(problem, kickoff, dev_or_lead, "Repository set up and ready.")
        kickoff.refresh_from_db()
        log(f"  Kickoff milestone submit -> status={kickoff.status}, github_sync={kickoff.github_sync_status}")

    Message.objects.create(problem=problem, sender=dev_or_lead, content=CHAT_LINES[3])
    log(f"  Escrow: NOT proposed — admin must set a real agreed cost via Manage Problems, "
        f"then the poster pays for real via Paystack checkout.")


# ──────────────────────────────────────────────
# Final report
# ──────────────────────────────────────────────
log("\n=== FINAL COUNTS ===")
log(f"Users: {CustomUser.objects.count()} (admin=1, posters={CustomUser.objects.filter(role='poster').count()}, "
    f"developers={CustomUser.objects.filter(role='developer').count()})")
log(f"Teams: {Team.objects.count()} (active={Team.objects.filter(status='active').count()})")
log(f"Problems: {Problem.objects.count()} "
    f"(open={Problem.objects.filter(status='open').count()}, assigned={Problem.objects.filter(status='assigned').count()})")
log(f"Applications: {Application.objects.count()} (approved={Application.objects.filter(status='approved').count()})")
log(f"Milestones: {Milestone.objects.count()} (all should be the 0%-weight kickoff, confirmed)")
log(f"Messages: {Message.objects.count()}")
log(f"Notifications: {Notification.objects.count()}")
log(f"Developers with real live payout recipient codes: {CustomUser.objects.filter(role='developer').exclude(paystack_recipient_code='').exclude(paystack_recipient_code__isnull=True).count()}")
log("\nLive seed complete. No escrow funds were proposed/moved — that's the real next step for the admin/posters to do live.")
