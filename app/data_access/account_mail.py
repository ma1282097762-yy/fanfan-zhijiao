"""TLS-only SMTP delivery for short-lived account challenges."""
import os
import smtplib
import ssl
from email.message import EmailMessage

from fastapi import HTTPException


def config():
    host = os.getenv('SMTP_HOST', '').strip()
    user = os.getenv('SMTP_USER', '').strip()
    password = os.getenv('SMTP_PASSWORD', '')
    sender = os.getenv('SMTP_FROM') or user
    port = os.getenv('SMTP_PORT', '465')
    if not (host and user and password and sender and port in {'465', '587'}):
        raise HTTPException(503, '邮件服务尚未配置，请联系部署者。已有账号可使用备用恢复码找回密码。')
    return host, int(port), user, password, sender


def send(email, purpose, code):
    host, port, user, password, sender = config()
    action = '重设密码' if purpose == 'reset' else '验证邮箱'
    message = EmailMessage()
    message['From'], message['To'] = sender, email
    message['Subject'] = '饭饭之交 · ' + action
    message.set_content(f'你正在饭饭之交{action}。验证码为 {code}，10 分钟内有效。请勿转发。若非本人操作，可忽略本邮件。')
    context = ssl.create_default_context()
    if port == 465:
        connection = smtplib.SMTP_SSL(host, port, timeout=10, context=context)
    else:
        connection = smtplib.SMTP(host, port, timeout=10)
    with connection as client:
        if port == 587:
            client.starttls(context=context)
        client.login(user, password)
        client.send_message(message)
