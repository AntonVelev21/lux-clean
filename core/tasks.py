from celery import shared_task
from django.core.management import call_command

from core.emails.order_confirmation_email import send_order_confirmation_email


@shared_task
def proceed_send_order_confirmation_email(context):
    send_order_confirmation_email(context=context)


@shared_task
def proceed_change_orders_status_command():
    call_command('change_orders_status')