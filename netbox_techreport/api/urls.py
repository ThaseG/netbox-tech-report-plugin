from netbox.api.routers import NetBoxRouter

from . import views

app_name = 'netbox_techreport-api'

# URL slugs from data-model.txt: /api/plugins/techreport/alerts/, .../emails/, .../exclude/
router = NetBoxRouter()
router.register('alerts', views.AlertViewSet)
router.register('emails', views.EmailServerViewSet)
router.register('exclude', views.ExcludeRuleViewSet)

urlpatterns = router.urls
