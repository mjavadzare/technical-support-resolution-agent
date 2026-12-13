from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.exceptions import NotFound

from support.access import membership_for, tickets_for
from support.models import Job, JobAttempt, JobState, Membership, Organization, Ticket


class DomainModelTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(name="First", slug="first")
        self.user = get_user_model().objects.create_user(username="customer")
        Membership.objects.create(user=self.user, organization=self.organization)
        self.job = Job.objects.create(
            organization=self.organization,
            requester=self.user,
            input_bytes=b"immutable",
            input_sha256="a" * 64,
        )

    def test_database_rejects_two_active_attempts(self):
        JobAttempt.objects.create(job=self.job, number=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            JobAttempt.objects.create(job=self.job, number=2)

    def test_failed_attempt_is_preserved_when_new_attempt_is_created(self):
        old = JobAttempt.objects.create(job=self.job, number=1, state=JobState.FAILED)
        new = JobAttempt.objects.create(job=self.job, number=2)
        self.assertEqual(self.job.attempts.count(), 2)
        old.refresh_from_db()
        self.assertEqual(old.state, JobState.FAILED)
        self.assertNotEqual(old.id, new.id)

    def test_attempt_numbers_are_unique_even_after_failure(self):
        JobAttempt.objects.create(job=self.job, number=1, state=JobState.FAILED)
        with self.assertRaises(IntegrityError), transaction.atomic():
            JobAttempt.objects.create(job=self.job, number=1)

    def test_customers_cannot_read_colleague_or_foreign_tickets(self):
        colleague = get_user_model().objects.create_user(username="colleague")
        Membership.objects.create(user=colleague, organization=self.organization)
        Ticket.objects.create(
            organization=self.organization, requester=colleague, job=self.job, message="Private"
        )
        self.assertEqual(tickets_for(self.user).count(), 0)

    def test_operator_can_read_same_organization_tickets(self):
        operator = get_user_model().objects.create_user(username="operator")
        Membership.objects.create(
            user=operator, organization=self.organization, role=Membership.Role.OPERATOR
        )
        Ticket.objects.create(
            organization=self.organization, requester=self.user, job=self.job, message="Help"
        )
        self.assertEqual(tickets_for(operator).count(), 1)

    def test_principal_without_membership_has_no_application_access(self):
        outsider = get_user_model().objects.create_user(username="outsider")
        with self.assertRaises(NotFound):
            membership_for(outsider)
