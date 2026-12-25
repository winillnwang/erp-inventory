from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission

from .services import review_order


def demo_reviewer():
    user, created = get_user_model().objects.get_or_create(username="erp_seed_reviewer")
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    user.user_permissions.add(Permission.objects.get(
        content_type__app_label="inventory", codename="review_order"
    ))
    return user


def approve_for_demo(order, owner, reviewer):
    submitted = review_order(order=order, action="submit", version=order.version, note="", user=owner)
    return review_order(
        order=submitted, action="approve", version=submitted.version, note="展示｜覆核數量及單價", user=reviewer,
    )
