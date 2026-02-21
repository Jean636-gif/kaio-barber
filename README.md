# Kaio Barber 💈 — Agendamento Online (Streamlit)

Sistema de agendamento com:
- Login (Cliente / Barbeiro)
- Cadastro de cliente
- "Esqueci a senha" com código por e-mail (OTP) e expiração
- Agenda de segunda a sábado (09:30–20:00) com intervalos de 1h
- Bloqueio automático de horários (UNIQUE no banco)

## Rodar localmente

### 1) Criar ambiente e instalar
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Mac/Linux:
# source .venv/bin/activate

pip install -r requirements.txt