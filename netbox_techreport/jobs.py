"""
The nightly alert job: a NetBox system job, scheduled by the rqworker at startup and re-scheduled every 24 hours.
It is pinned to 00:01 in NetBox's TIME_ZONE (data-model.txt: "a snapshot minute after midnight"); its runs, with
the per-alert summary as job data and log, are listed under Operations > Jobs.

Each run is scheduled 24 hours after the previous one, so across a daylight saving change it runs an hour off
until the rqworker is restarted (which pins it to 00:01 again).
"""

from datetime import timedelta

from django.utils import timezone
from netbox.jobs import JobRunner, system_job

from .alerts import run_alerts

DAILY = 24 * 60  # minutes


def next_run_at(now=None):
    """The next 00:01 (local time) after `now`."""
    now = timezone.localtime(now)
    run = now.replace(hour=0, minute=1, second=0, microsecond=0)
    if run <= now:
        run += timedelta(days=1)
    return run


@system_job(interval=DAILY)
class ExpirationAlertJob(JobRunner):
    class Meta:
        name = 'Tech Reports expiration alerts'

    @classmethod
    def enqueue_once(cls, instance=None, schedule_at=None, interval=None, *args, **kwargs):
        # NetBox schedules system jobs right away; this one runs at the next 00:01 instead.
        return super().enqueue_once(instance, schedule_at or next_run_at(), interval, *args, **kwargs)

    def run(self, *args, **kwargs):
        summary = run_alerts(timezone.localdate())
        self.job.data = summary
        for result in summary['alerts']:
            self.logger.info(
                f'{result["alert"]}: {result["matching"]} matching item(s), alert sent for {result["sent"]}'
            )
        if not summary['alerts']:
            self.logger.info('No alerts defined.')
