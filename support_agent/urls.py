from django.urls import include, path

from clinical.browser import workspace as clinical_workspace
from support.dashboard import dashboard
from support.downloads import LocalizedReportView, sample_download
from support.health import live, operations, ready
from support.i18n import language_catalog
from support.operator_views import (
    OperatorFeedbackView,
    OperatorIdentityView,
    OperatorQueueView,
    OperatorTicketView,
    SelfPilotView,
)
from support.views import (
    ActionExecuteView,
    ActionReviewView,
    ActionView,
    InvestigationListView,
    InvestigationView,
    JobView,
    ReplacementView,
    ReportView,
    TicketListView,
    TicketView,
    ToolView,
    UploadView,
)

urlpatterns = [
    path("clinical/", clinical_workspace),
    path("api/clinical/v1/", include("clinical.urls")),
    path("", dashboard, name="workspace"),
    path("api/i18n/<str:language>/", language_catalog),
    path("api/samples/<str:language>/", sample_download),
    path("api/operator/me/", OperatorIdentityView.as_view()),
    path("api/operator/pilots/<uuid:session_id>/", SelfPilotView.as_view()),
    path("api/operator/tickets/", OperatorQueueView.as_view()),
    path("api/operator/tickets/<uuid:ticket_id>/", OperatorTicketView.as_view()),
    path("api/operator/tickets/<uuid:ticket_id>/feedback/", OperatorFeedbackView.as_view()),
    path("health/live/", live),
    path("health/ready/", ready),
    path("health/operations/", operations),
    path("api/uploads/", UploadView.as_view()),
    path("api/tickets/", TicketListView.as_view()),
    path("api/tickets/<uuid:ticket_id>/", TicketView.as_view()),
    path("api/tickets/<uuid:ticket_id>/replacements/", ReplacementView.as_view()),
    path("api/jobs/<uuid:job_id>/", JobView.as_view()),
    path("api/jobs/<uuid:job_id>/report/", ReportView.as_view()),
    path("api/jobs/<uuid:job_id>/report.csv", LocalizedReportView.as_view()),
    path("api/tickets/<uuid:ticket_id>/tools/<str:tool_name>/", ToolView.as_view()),
    path("api/tickets/<uuid:ticket_id>/investigations/", InvestigationListView.as_view()),
    path("api/tickets/<uuid:ticket_id>/investigations/<uuid:run_id>/", InvestigationView.as_view()),
    path("api/tickets/<uuid:ticket_id>/actions/<uuid:action_id>/", ActionView.as_view()),
    path(
        "api/tickets/<uuid:ticket_id>/actions/<uuid:action_id>/review/", ActionReviewView.as_view()
    ),
    path(
        "api/tickets/<uuid:ticket_id>/actions/<uuid:action_id>/execute/",
        ActionExecuteView.as_view(),
    ),
]
