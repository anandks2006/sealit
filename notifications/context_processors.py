def unread_count(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return {"unread_notification_count": user.notifications.filter(read_at__isnull=True).count()}
    return {"unread_notification_count": 0}
