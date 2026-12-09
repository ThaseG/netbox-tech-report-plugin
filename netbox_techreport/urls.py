from django.urls import include, path
from utilities.urls import get_model_urls

from . import views

app_name = 'netbox_techreport'


def model_urls(prefix, model_name):
    """List / add / bulk routes plus every registered detail view (detail, edit, delete, changelog, journal)."""
    return [
        path(f'{prefix}/', include(get_model_urls('netbox_techreport', model_name, detail=False))),
        path(f'{prefix}/<int:pk>/', include(get_model_urls('netbox_techreport', model_name))),
    ]


# URL slugs from data-model.txt.
urlpatterns = (
    # Reports
    path('expirations/', views.ExpirationReportView.as_view(), name='expirations'),
    # Rules
    *model_urls('alerts', 'alert'),
    # Settings
    *model_urls('emails', 'emailserver'),
    *model_urls('exclude', 'excluderule'),
)
