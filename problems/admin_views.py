"""Admin dashboard CRUD for Problems (item 1).

Soft-delete only; blocked outright for a problem with an active/in-progress
team attached (status == 'assigned') unless the admin explicitly confirms.
"""

from decimal import Decimal

from django.contrib import messages
from django.db.models import Sum, Q
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from AfriSolve.mixins import admin_required
from .models import Problem, Milestone, Escrow, Application
from .forms import ProblemAdminForm, CATEGORY_CHOICES


@admin_required
def problem_admin_list_view(request):
    problems = Problem.objects.filter(is_deleted=False).select_related('poster').order_by('-created_at')

    # A single search box covers title, poster username, and location —
    # separate text filters for each used to crowd the filter bar out of
    # room, and all three are just as easily reached by one broad search.
    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    category = request.GET.get('category', '')
    posted_on = request.GET.get('posted_on', '')

    if q:
        problems = problems.filter(
            Q(title__icontains=q) | Q(poster__username__icontains=q) | Q(location__icontains=q)
        )
    if status in dict(Problem.STATUS_CHOICES):
        problems = problems.filter(status=status)
    if category:
        problems = problems.filter(category=category)
    if posted_on:
        problems = problems.filter(created_at__date=posted_on)

    paginator = Paginator(problems, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        "page_obj": page_obj,
        "status_choices": Problem.STATUS_CHOICES,
        "category_choices": CATEGORY_CHOICES,
        "q": q, "status": status, "category": category,
        "posted_on": posted_on,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax') == '1':
        html = render_to_string("problems/_admin_list_results.html", context, request=request)
        return JsonResponse({"html": html})

    return render(request, "problems/admin_list.html", context)


@admin_required
def problem_admin_create_view(request):
    if request.method == "POST":
        form = ProblemAdminForm(request.POST)
        if form.is_valid():
            problem = form.save()
            messages.success(request, f"Problem '{problem.title}' was created.")
            return redirect("problems:problem_admin_list")
        messages.error(request, "Please fix the errors below.")
    else:
        form = ProblemAdminForm()
    return render(request, "problems/admin_form.html", {"form": form, "mode": "create"})


@admin_required
def problem_admin_update_view(request, pk):
    target = get_object_or_404(Problem, pk=pk, is_deleted=False)
    if request.method == "POST":
        form = ProblemAdminForm(request.POST, instance=target)
        if form.is_valid():
            form.save()
            messages.success(request, f"Problem '{target.title}' was updated.")
            return redirect("problems:problem_admin_list")
        messages.error(request, "Please fix the errors below.")
    else:
        form = ProblemAdminForm(instance=target)
    return render(request, "problems/admin_form.html", {"form": form, "mode": "update", "target": target})


@admin_required
def problem_admin_delete_view(request, pk):
    target = get_object_or_404(Problem, pk=pk, is_deleted=False)
    is_active_project = target.status == 'assigned'

    if request.method == "POST":
        confirmed = request.POST.get('confirm_disrupt') == 'on'
        if is_active_project and not confirmed:
            messages.error(
                request,
                "This problem has an active team/developer assigned. "
                "Check the confirmation box to proceed anyway.",
            )
            return render(request, "problems/admin_delete_confirm.html", {
                "target": target, "is_active_project": is_active_project,
            })

        target.is_deleted = True
        target.save()
        messages.success(request, f"Problem '{target.title}' was deleted (soft-delete).")
        return redirect("problems:problem_admin_list")

    return render(request, "problems/admin_delete_confirm.html", {
        "target": target, "is_active_project": is_active_project,
    })


# ──────────────────────────────────────────────
# Milestone definition + GitHub sync status (item 3)
# ──────────────────────────────────────────────

@admin_required
def problem_milestones_admin_view(request, pk):
    """Define the weighted milestone set for a problem. Percentages must sum
    to 100 across all of a problem's milestones."""
    problem = get_object_or_404(Problem, pk=pk, is_deleted=False)

    if request.method == "POST":
        if request.POST.get('action') == 'delete':
            Milestone.objects.filter(pk=request.POST.get('milestone_id'), problem=problem).delete()
            messages.success(request, "Milestone removed.")
            return redirect("problems:problem_milestones_admin", pk=pk)

        title = request.POST.get('title', '').strip()
        weight_raw = request.POST.get('percentage_weight', '').strip()
        try:
            weight = Decimal(weight_raw)
        except Exception:
            weight = None

        if not title or weight is None or weight <= 0:
            messages.error(request, "Enter a title and a positive percentage weight.")
        else:
            existing_total = problem.milestones.exclude(
                pk=request.POST.get('milestone_id') or None
            ).exclude(status='rejected').aggregate(
                total=Sum('percentage_weight')
            )['total'] or Decimal('0')
            if existing_total + weight > Decimal('100'):
                messages.error(
                    request,
                    f"Milestone weights can't exceed 100% total (already at {existing_total}%, "
                    f"adding {weight}% would be {existing_total + weight}%).",
                )
            else:
                order = problem.milestones.count()
                Milestone.objects.create(
                    problem=problem, title=title, percentage_weight=weight, order=order,
                    proposed_by=request.user,
                )
                messages.success(request, f"Milestone '{title}' added.")
        return redirect("problems:problem_milestones_admin", pk=pk)

    milestones = problem.milestones.all()
    total_weight = milestones.exclude(status='rejected').aggregate(
        total=Sum('percentage_weight')
    )['total'] or Decimal('0')
    remaining_weight = Decimal('100') - total_weight
    return render(request, "problems/admin_milestones.html", {
        "problem": problem, "milestones": milestones, "total_weight": total_weight,
        "remaining_weight": remaining_weight,
    })


@admin_required
def github_sync_status_view(request):
    """Admin-facing view of every milestone's GitHub sync state, with a
    manual retry for failed/pending ones."""
    milestones = Milestone.objects.exclude(github_sync_status='not_synced').select_related('problem').order_by('-confirmed_at')
    return render(request, "problems/github_sync_status.html", {"milestones": milestones})


@admin_required
@require_POST
def github_sync_retry_view(request, milestone_id):
    milestone = get_object_or_404(Milestone, pk=milestone_id)
    try:
        from .tasks import sync_milestone_github_task
        sync_milestone_github_task.delay(milestone.id)
        messages.success(request, f"Re-queued GitHub sync for milestone '{milestone.title}'.")
    except Exception as exc:
        milestone.github_sync_status = 'failed'
        milestone.github_sync_error = f"Could not queue sync task: {exc}"
        milestone.save(update_fields=['github_sync_status', 'github_sync_error'])
        messages.error(request, f"Could not queue sync task: {exc}")
    return redirect("problems:github_sync_status")


# ──────────────────────────────────────────────
# Escrow management — view-only list (escrows aren't created/edited/deleted
# here; every real action — fund, release, dispute, forfeit — happens on the
# project's chat page, same as the dashboard's inline "Escrow Management"
# table). This just gives admins a real, searchable, filterable destination
# for "Active Escrows" instead of Django's built-in /admin/.
# ──────────────────────────────────────────────

@admin_required
def escrow_admin_list_view(request):
    escrows = Escrow.objects.select_related('problem', 'problem__poster', 'problem__assigned_developer').order_by('-created_at')

    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')

    if q:
        escrows = escrows.filter(
            Q(problem__title__icontains=q) |
            Q(problem__poster__username__icontains=q) |
            Q(problem__assigned_developer__username__icontains=q)
        )
    if status in dict(Escrow.STATUS_CHOICES):
        escrows = escrows.filter(status=status)

    paginator = Paginator(escrows, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        "page_obj": page_obj,
        "status_choices": Escrow.STATUS_CHOICES,
        "q": q, "status": status,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax') == '1':
        html = render_to_string("problems/_admin_escrow_list_results.html", context, request=request)
        return JsonResponse({"html": html})

    return render(request, "problems/admin_escrow_list.html", context)


# ──────────────────────────────────────────────
# Developer Proposals — dedicated admin page for reviewing/approving or
# rejecting Applications. Previously this only lived as an in-page section
# on the dashboard; it now has its own searchable, filterable destination
# like every other "Manage X" admin page, and the sidebar's "Project
# Proposals" link points here instead of a dashboard anchor.
# ──────────────────────────────────────────────

@admin_required
def proposals_admin_list_view(request):
    applications = Application.objects.select_related(
        'problem', 'developer', 'team'
    ).order_by('-created_at')

    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', 'pending')

    if q:
        applications = applications.filter(
            Q(problem__title__icontains=q) |
            Q(developer__username__icontains=q) |
            Q(team__name__icontains=q)
        )
    if status in dict(Application.STATUS_CHOICES):
        applications = applications.filter(status=status)

    paginator = Paginator(applications, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    context = {
        "page_obj": page_obj,
        "status_choices": Application.STATUS_CHOICES,
        "q": q, "status": status,
    }

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax') == '1':
        html = render_to_string("problems/_admin_proposals_list_results.html", context, request=request)
        return JsonResponse({"html": html})

    return render(request, "problems/admin_proposals_list.html", context)
