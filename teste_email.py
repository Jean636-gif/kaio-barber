import smtplib
from email.mime.text import MIMEText

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
SMTP_USER = "jeandev26@gmail.com"
SMTP_PASS = "mmzpwpsrkqvmdktw"

msg = MIMEText("Teste de envio Kaio Barber", "plain", "utf-8")
msg["Subject"] = "Teste SMTP"
msg["From"] = SMTP_USER
msg["To"] = SMTP_USER

with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
    server.starttls()
    server.login(SMTP_USER, SMTP_PASS)
    server.send_message(msg)

print("Enviado com sucesso!")