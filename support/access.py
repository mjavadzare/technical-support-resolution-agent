from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound

from support.models import Job, Membership, Ticket


def membership_for(user):
    if not user.is_authenticated:
        raise NotFound()
    try:
        # A background investigation can outlive the request that loaded the user.
        # Recheck revocations rather than reusing Django's related-object cache.
        return Membership.objects.select_related("organization").get(
            user_id=user.pk, user__is_active=True
        )
    except Membership.DoesNotExist as exc:
        raise NotFound() from exc


def tickets_for(user):
    membership = membership_for(user)
    queryset = Ticket.objects.filter(organization=membership.organization)
    if membership.role == Membership.Role.CUSTOMER:
        queryset = queryset.filter(requester=user)
    return queryset


def ticket_for(user, ticket_id):
    return get_object_or_404(tickets_for(user), pk=ticket_id)


def job_for(user, job_id):
    membership = membership_for(user)
    queryset = Job.objects.filter(
        organization=membership.organization, ticket__in=tickets_for(user)
    )
    return get_object_or_404(queryset.select_related("current_attempt"), pk=job_id)
