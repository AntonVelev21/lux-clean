from celery import shared_task
from core.emails.order_confirmation_email import send_order_confirmation_email


@shared_task
def proceed_send_order_confirmation_email(context):
    send_order_confirmation_email(context=context)