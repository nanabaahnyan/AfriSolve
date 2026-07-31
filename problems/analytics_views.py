"""Item 7: real-time admin analytics — aggregated via the ORM (TruncDate/
TruncWeek + annotate/aggregate), never by looping over full querysets in
Python. All data is live from the database; nothing here is hardcoded."""

from datetime import timedelta

from django.db.models import Count, Sum, Q
from django.db.models.functions import TruncDate, TruncWeek
from django.http import JsonResponse
from django.utils import timezone

from AfriSolve.mixins import admin_required
from users.models import CustomUser
from problems.models import Problem, Escrow, EscrowTransaction
from teams.models import Team

RANGE_DAYS = {'7d': 7, '30d': 30, '90d': 90, 'all': None}


def _range_start(range_key):
    days = RANGE_DAYS.get(range_key, 30)
    if days is None:
        return None
    return timezone.now() - timedelta(days=days)


def _trunc_fn(range_key):
    # Daily buckets for short windows, weekly for longer ones so the series
    # doesn't get too dense to read.
    return TruncDate if range_key in ('7d', '30d') else TruncWeek


@admin_required
def dashboard_analytics_view(request):
    range_key = request.GET.get('range', '30d')
    if range_key not in RANGE_DAYS:
        range_key = '30d'
    start = _range_start(range_key)
    trunc = _trunc_fn(range_key)

    users_qs = CustomUser.objects.filter(is_deleted=False)
    problems_qs = Problem.objects.filter(is_deleted=False)
    teams_qs = Team.objects.all()
    transactions_qs = EscrowTransaction.objects.all()
    if start:
        users_qs = users_qs.filter(date_joined__gte=start)
        problems_qs = problems_qs.filter(created_at__gte=start)
        teams_qs = teams_qs.filter(created_at__gte=start)
        transactions_qs = transactions_qs.filter(created_at__gte=start)

    # 1. User growth over time
    user_growth = list(
        users_qs.annotate(period=trunc('date_joined')).values('period')
        .annotate(count=Count('id')).order_by('period')
    )

    # 2. Problems posted vs resolved
    problems_posted = list(
        problems_qs.annotate(period=trunc('created_at')).values('period')
        .annotate(count=Count('id')).order_by('period')
    )
    problems_resolved = list(
        problems_qs.filter(status='completed').annotate(period=trunc('updated_at')).values('period')
        .annotate(count=Count('id')).order_by('period')
    )

    # 3. Payment/escrow volume — funded (deposit+topup), released, pending
    volume = transactions_qs.aggregate(
        funded=Sum('amount', filter=Q(type__in=['deposit', 'topup'])),
        released=Sum('amount', filter=Q(type__in=['release', 'forfeit'])),
    )
    pending_escrow = Escrow.objects.filter(status='awaiting_topup').count()

    # 4. Team formation activity
    team_formation = list(
        teams_qs.annotate(period=trunc('created_at')).values('period')
        .annotate(count=Count('id')).order_by('period')
    )

    # 5. Verification status breakdown (not date-filtered — a snapshot)
    verified_count = CustomUser.objects.filter(is_deleted=False, is_verified=True).count()
    unverified_count = CustomUser.objects.filter(is_deleted=False, is_verified=False).count()

    def serialize(series):
        return [{'date': row['period'].isoformat() if row['period'] else None, 'count': row['count']} for row in series]

    return JsonResponse({
        'range': range_key,
        'user_growth': serialize(user_growth),
        'problems_posted': serialize(problems_posted),
        'problems_resolved': serialize(problems_resolved),
        'escrow_volume': {
            'funded': float(volume['funded'] or 0),
            'released': float(volume['released'] or 0),
            'pending_topup_count': pending_escrow,
        },
        'team_formation': serialize(team_formation),
        'verification_breakdown': {
            'verified': verified_count,
            'unverified': unverified_count,
        },
        # Live summary cards (item 7 requirement: cards reflect real counts,
        # not just the charts) — unaffected by the date-range filter.
        'summary': _summary(),
    })


def _summary():
    total_problems = Problem.objects.filter(is_deleted=False).count()
    completed_problems = Problem.objects.filter(is_deleted=False, status='completed').count()
    completion_rate = round((completed_problems / total_problems) * 100) if total_problems else 0
    active_developers_count = CustomUser.objects.filter(
        is_deleted=False, role='developer', assigned_problems__status__in=['assigned', 'in_progress']
    ).distinct().count()

    return {
        'total_users': CustomUser.objects.filter(is_deleted=False).count(),
        'total_problems': total_problems,
        'completed_problems': completed_problems,
        'completion_rate': completion_rate,
        'total_teams': Team.objects.count(),
        'active_escrows': Escrow.objects.exclude(
            status__in=['completed', 'cancelled', 'forfeited_by_developer', 'forfeited_by_poster']
        ).count(),
        'active_developers_count': active_developers_count,
        'unverified_users_count': CustomUser.objects.filter(is_deleted=False, is_verified=False).count(),
    }
