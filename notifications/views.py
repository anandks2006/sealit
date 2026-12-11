from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from django.contrib import messages

from .forms import ReminderForm
from .models import Notification


@login_required
def notification_list(request):
    notifications = request.user.notifications.all()[:100]
    return render(request, "notifications/list.html", {"notifications": notifications})


@login_required
def reminder_create(request):
    """User-created reminder (PRD 4.13)."""
    if request.method == "POST":
        form = ReminderForm(request.POST)
        if form.is_valid():
            Notification.objects.create(
                user=request.user,
                notification_type=form.cleaned_data["notification_type"],
                title=form.cleaned_data["title"],
                message=form.cleaned_data["message"],
                due_date=form.cleaned_data["due_date"],
            )
            messages.success(request, "Reminder saved.")
            return redirect("notifications:list")
    else:
        form = ReminderForm()
    return render(request, "notifications/reminder_form.html", {"form": form})


@login_required
@require_POST
def mark_read(request, pk):
    Notification.objects.filter(pk=pk, user=request.user).update(read_at=timezone.now())
    return redirect("notifications:list")


@login_required
@require_POST
def mark_all_read(request):
    request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
    return redirect("notifications:list")
