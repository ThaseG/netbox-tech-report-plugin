from netbox.api.viewsets import NetBoxModelViewSet

from .. import filtersets, models
from ..models import SELECTOR_FIELDS
from . import serializers


class EmailServerViewSet(NetBoxModelViewSet):
    queryset = models.EmailServer.objects.prefetch_related('tags')
    serializer_class = serializers.EmailServerSerializer
    filterset_class = filtersets.EmailServerFilterSet


class AlertViewSet(NetBoxModelViewSet):
    queryset = models.Alert.objects.select_related('email_settings').prefetch_related(*SELECTOR_FIELDS, 'tags')
    serializer_class = serializers.AlertSerializer
    filterset_class = filtersets.AlertFilterSet


class ExcludeRuleViewSet(NetBoxModelViewSet):
    queryset = models.ExcludeRule.objects.select_related('requestor').prefetch_related(*SELECTOR_FIELDS, 'tags')
    serializer_class = serializers.ExcludeRuleSerializer
    filterset_class = filtersets.ExcludeRuleFilterSet
