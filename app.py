import os
import sqlite3
from contextlib import closing
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
import secrets
import smtplib
from email.mime.text import MIMEText

import bcrypt
import streamlit as st

# =========================================================
# BRAND / CONFIG
# =========================================================
TZ = ZoneInfo("America/Sao_Paulo")
DB_PATH = "kaio_barber.db"  # local file (atenção: Streamlit Cloud pode não persistir)

BRAND_NAME = "Kaio Barber"

OPEN_TIME = time(9, 30)
CLOSE_TIME = time(20, 0)
SLOT_MINUTES = 60  # 1h

# =========================================================
# PAGE
# =========================================================
st.set_page_config(page_title=f"{BRAND_NAME} | Agendamentos", page_icon="💈", layout="centered")

# =========================================================
# SECRETS / ENV
# =========================================================
def get_secret(key: str, default: str = "") -> str:
    """
    1) Streamlit Cloud: st.secrets["KEY"]
    2) Local: env var KEY
    """
    try:
        if hasattr(st, "secrets") and key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.getenv(key, default)

SMTP_HOST = get_secret("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(get_secret("SMTP_PORT", "587"))
SMTP_USER = get_secret("SMTP_USER", "")
SMTP_PASS = get_secret("SMTP_PASS", "")
FROM_NAME = get_secret("FROM_NAME", BRAND_NAME)

# Conta de barbeiro seed (para primeiro acesso)
BARBER_SEED_EMAIL = get_secret("BARBER_EMAIL", "barbeiro@kaiobarber.com")
BARBER_SEED_PASS = get_secret("BARBER_PASSWORD", "Kai0@123")  # TROQUE via secrets/env
BARBER_SEED_NAME = get_secret("BARBER_NAME", "Kaio (Barbeiro)")

# =========================================================
# STYLES (Orange + barbershop)
# =========================================================
st.markdown(
    """
<style>
:root{
  --kb-bg:#0f0f10; --kb-text:#f2f2f2; --kb-muted:rgba(242,242,242,.72);
  --kb-orange:#ff7a18; --kb-orange2:#ff9a3d; --kb-border:rgba(255,122,24,.22);
}
.stApp{
  background: radial-gradient(1200px 800px at 15% 10%, rgba(255,122,24,.18), transparent 60%),
              radial-gradient(900px 700px at 85% 15%, rgba(255,154,61,.12), transparent 55%),
              linear-gradient(180deg,#0b0b0c 0%,#0f0f10 100%);
  color: var(--kb-text);
}
.block-container{ padding-top:2.2rem; padding-bottom:2.5rem; max-width:920px; }
header[data-testid="stHeader"]{background:transparent;}
#MainMenu, footer{visibility:hidden;}

.kb-hero{
  border:1px solid var(--kb-border);
  background: linear-gradient(180deg, rgba(255,122,24,.10), rgba(255,122,24,.04));
  padding:18px; border-radius:18px;
  box-shadow:0 10px 30px rgba(0,0,0,.25);
  margin-bottom:14px;
}
.kb-title{font-size:30px;font-weight:900;margin:0;}
.kb-sub{margin-top:6px;color:var(--kb-muted);font-size:14px;}
.kb-badges{margin-top:12px;display:flex;flex-wrap:wrap;gap:8px;}
.kb-badge{
  border:1px solid rgba(255,122,24,.32);
  background:rgba(255,122,24,.10);
  padding:6px 10px;border-radius:999px;font-size:12px;
}

div[data-testid="stContainer"][border="true"]{
  border:1px solid rgba(255,122,24,.22) !important;
  background: linear-gradient(180deg, rgba(255,255,255,.04), rgba(255,255,255,.02)) !important;
  border-radius:16px !important;
}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div,
div[data-baseweb="textarea"] > div{
  background-color: rgba(255,255,255,.04) !important;
  border: 1px solid rgba(255,122,24,.18) !important;
  border-radius: 12px !important;
}
label{ color: rgba(242,242,242,.82) !important; }

.stButton > button{
  border-radius:12px !important;
  border:1px solid rgba(255,122,24,.40) !important;
  background: linear-gradient(180deg, rgba(255,122,24,.92), rgba(255,122,24,.80)) !important;
  color:#111 !important;
  font-weight:900 !important;
  padding: 0.6rem 0.95rem !important;
  box-shadow:0 10px 18px rgba(0,0,0,.25);
}
.stButton > button:hover{
  transform: translateY(-1px);
  border-color: rgba(255,154,61,.62) !important;
  background: linear-gradient(180deg, rgba(255,154,61,.95), rgba(255,122,24,.85)) !important;
}
.stButton > button:active{ transform: translateY(0px); }

hr{ border-color: rgba(255,122,24,.20) !important; }
.kb-caption{ color: var(--kb-muted); font-size: 12px; }
</style>
""",
    unsafe_allow_html=True,
)

# =========================================================
# DB
# =========================================================
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    with closing(get_conn()) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL CHECK(role IN ('client','barber')),
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                phone TEXT,
                password_hash BLOB NOT NULL,
                created_at_iso TEXT NOT NULL
            );
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                start_iso TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL,
                service TEXT,
                created_at_iso TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS password_resets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                code_hash BLOB NOT NULL,
                expires_at_iso TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0
            );
        """)
        conn.commit()

def ensure_barber_account():
    """
    Cria uma conta de barbeiro padrão (seed) se não existir.
    Ajuste via secrets/env:
      BARBER_EMAIL, BARBER_PASSWORD, BARBER_NAME
    """
    with closing(get_conn()) as conn:
        row = conn.execute("SELECT id FROM users WHERE email = ?", (BARBER_SEED_EMAIL.strip().lower(),)).fetchone()
        if row:
            return
        ph = bcrypt.hashpw(BARBER_SEED_PASS.encode("utf-8"), bcrypt.gensalt())
        conn.execute("""
            INSERT INTO users(role, name, email, phone, password_hash, created_at_iso)
            VALUES('barber', ?, ?, ?, ?, ?)
        """, (BARBER_SEED_NAME, BARBER_SEED_EMAIL.strip().lower(), "", ph, datetime.now(TZ).isoformat()))
        conn.commit()

def create_user(role: str, name: str, email: str, phone: str, password: str):
    ph = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    with closing(get_conn()) as conn:
        conn.execute("""
            INSERT INTO users(role, name, email, phone, password_hash, created_at_iso)
            VALUES(?, ?, ?, ?, ?, ?)
        """, (role, name.strip(), email.strip().lower(), phone.strip(), ph, datetime.now(TZ).isoformat()))
        conn.commit()

def auth_user(email: str, password: str):
    with closing(get_conn()) as conn:
        row = conn.execute("""
            SELECT id, role, name, email, phone, password_hash
            FROM users WHERE email = ?
        """, (email.strip().lower(),)).fetchone()
    if not row:
        return None
    user_id, role, name, email_db, phone, ph = row
    if bcrypt.checkpw(password.encode("utf-8"), ph):
        return {"id": user_id, "role": role, "name": name, "email": email_db, "phone": phone}
    return None

def set_user_password(email: str, new_password: str):
    ph = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt())
    with closing(get_conn()) as conn:
        conn.execute("UPDATE users SET password_hash = ? WHERE email = ?", (ph, email.strip().lower()))
        conn.commit()

# =========================================================
# EMAIL SENDER
# =========================================================
def send_email(to_email: str, subject: str, body: str):
    if not SMTP_USER or not SMTP_PASS:
        raise RuntimeError("SMTP_USER/SMTP_PASS não configurados (secrets/env).")

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = subject
    msg["From"] = f"{FROM_NAME} <{SMTP_USER}>"
    msg["To"] = to_email

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASS)
        server.send_message(msg)

# =========================================================
# PASSWORD RESET (OTP)
# =========================================================
def create_reset_code(email: str) -> str:
    code = f"{secrets.randbelow(1000000):06d}"
    code_hash = bcrypt.hashpw(code.encode("utf-8"), bcrypt.gensalt())
    expires_at = (datetime.now(TZ) + timedelta(minutes=15)).isoformat()

    with closing(get_conn()) as conn:
        conn.execute("""
            INSERT INTO password_resets(email, code_hash, expires_at_iso, used)
            VALUES(?, ?, ?, 0)
        """, (email.strip().lower(), code_hash, expires_at))
        conn.commit()
    return code

def verify_reset_code(email: str, code: str) -> bool:
    email = email.strip().lower()
    now_iso = datetime.now(TZ).isoformat()

    with closing(get_conn()) as conn:
        row = conn.execute("""
            SELECT id, code_hash, expires_at_iso, used
            FROM password_resets
            WHERE email = ?
            ORDER BY id DESC
            LIMIT 1
        """, (email,)).fetchone()

        if not row:
            return False

        reset_id, code_hash, expires_at_iso, used = row

        if used == 1:
            return False
        if now_iso >= expires_at_iso:
            return False
        if not bcrypt.checkpw(code.encode("utf-8"), code_hash):
            return False

        conn.execute("UPDATE password_resets SET used = 1 WHERE id = ?", (reset_id,))
        conn.commit()
        return True

# =========================================================
# APPOINTMENTS
# =========================================================
def is_working_day(d: date) -> bool:
    return d.weekday() <= 5  # seg-sáb

def build_slots_for_day(d: date):
    start = datetime.combine(d, OPEN_TIME, tzinfo=TZ)
    close = datetime.combine(d, CLOSE_TIME, tzinfo=TZ)
    slots = []
    cur = start
    while cur + timedelta(minutes=SLOT_MINUTES) <= close:
        slots.append(cur)
        cur += timedelta(minutes=SLOT_MINUTES)
    return slots

def fmt_slot(dt: datetime) -> str:
    return dt.strftime("%d/%m/%Y %H:%M")

def list_appointments_between(start_dt: datetime, end_dt: datetime):
    with closing(get_conn()) as conn:
        rows = conn.execute("""
            SELECT a.id, a.start_iso, a.service, a.created_at_iso,
                   u.name, u.email, u.phone, u.id
            FROM appointments a
            JOIN users u ON u.id = a.user_id
            WHERE a.start_iso >= ? AND a.start_iso < ?
            ORDER BY a.start_iso ASC
        """, (start_dt.astimezone(TZ).isoformat(), end_dt.astimezone(TZ).isoformat())).fetchall()
    return rows

def get_occupied_start_isos_for_day(day: date):
    day_start = datetime.combine(day, time(0, 0), tzinfo=TZ)
    day_end = day_start + timedelta(days=1)
    rows = list_appointments_between(day_start, day_end)
    return set(r[1] for r in rows)

def create_appointment(start_dt: datetime, user_id: int, service: str):
    with closing(get_conn()) as conn:
        conn.execute("""
            INSERT INTO appointments(start_iso, user_id, service, created_at_iso)
            VALUES(?, ?, ?, ?)
        """, (start_dt.astimezone(TZ).isoformat(), user_id, service.strip(), datetime.now(TZ).isoformat()))
        conn.commit()

def delete_appointment(appt_id: int):
    with closing(get_conn()) as conn:
        conn.execute("DELETE FROM appointments WHERE id = ?", (appt_id,))
        conn.commit()

# =========================================================
# INIT
# =========================================================
init_db()
ensure_barber_account()

# =========================================================
# HERO
# =========================================================
st.markdown(
    f"""
<div class="kb-hero">
  <div class="kb-title">💈 {BRAND_NAME}</div>
  <div class="kb-sub">Agendamento online com login privado e opção <b>Esqueci a senha</b> ✂️🪒</div>
  <div class="kb-badges">
    <div class="kb-badge">🗓️ Seg–Sáb</div>
    <div class="kb-badge">⏰ 09:30–20:00</div>
    <div class="kb-badge">⏱️ Intervalos de 1h</div>
    <div class="kb-badge">🔒 Horário bloqueia automaticamente</div>
    <div class="kb-badge">🔐 Senha criptografada (bcrypt)</div>
  </div>
</div>
""",
    unsafe_allow_html=True,
)

# =========================================================
# SESSION
# =========================================================
if "user" not in st.session_state:
    st.session_state.user = None

# =========================================================
# AUTH UI
# =========================================================
tabs = st.tabs(["Entrar", "Criar conta", "Esqueci a senha"])

with tabs[0]:
    st.subheader("Entrar")
    with st.form("login_form"):
        email = st.text_input("E-mail", placeholder="voce@exemplo.com")
        password = st.text_input("Senha", type="password")
        ok = st.form_submit_button("Entrar")

    if ok:
        user = auth_user(email, password)
        if user:
            st.session_state.user = user
            st.success(f"Bem-vindo(a), {user['name']}!")
            st.rerun()
        else:
            st.error("E-mail ou senha inválidos.")

with tabs[1]:
    st.subheader("Criar conta (cliente)")
    with st.form("signup_form"):
        name = st.text_input("Nome *", placeholder="Ex: João Silva")
        email = st.text_input("E-mail *", placeholder="voce@exemplo.com")
        phone = st.text_input("WhatsApp (opcional)", placeholder="(xx) xxxxx-xxxx")
        password = st.text_input("Senha *", type="password")
        password2 = st.text_input("Confirmar senha *", type="password")
        ok = st.form_submit_button("Criar conta")

    if ok:
        if not name.strip() or not email.strip() or not password:
            st.error("Preencha nome, e-mail e senha.")
        elif password != password2:
            st.error("As senhas não coincidem.")
        elif len(password) < 6:
            st.error("Use uma senha com pelo menos 6 caracteres.")
        else:
            try:
                create_user("client", name, email, phone, password)
                st.success("Conta criada! Agora você já pode entrar na aba **Entrar**.")
            except sqlite3.IntegrityError:
                st.error("Esse e-mail já está cadastrado.")
            except Exception as e:
                st.error(f"Erro ao criar conta: {e}")

with tabs[2]:
    st.subheader("Esqueci a senha")
    st.caption("Você recebe um código por e-mail (válido por 15 minutos).")

    step = st.radio("Etapa:", ["1) Enviar código", "2) Validar e trocar senha"], horizontal=True)

    if step.startswith("1"):
        with st.form("reset_send_form"):
            email = st.text_input("Digite seu e-mail cadastrado", placeholder="voce@exemplo.com")
            ok = st.form_submit_button("Enviar código")

        if ok:
            with closing(get_conn()) as conn:
                exists = conn.execute("SELECT 1 FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()

            # Não revelar se existe (privacidade)
            if exists:
                try:
                    code = create_reset_code(email)
                    send_email(
                        to_email=email.strip().lower(),
                        subject=f"{BRAND_NAME} | Código de redefinição de senha",
                        body=(
                            f"Seu código de redefinição de senha é: {code}\n\n"
                            f"Ele expira em 15 minutos.\n\n"
                            f"Se você não solicitou isso, ignore este e-mail."
                        ),
                    )
                except Exception as e:
                    st.error("Não consegui enviar o e-mail. Confira SMTP_USER/SMTP_PASS nos secrets/env.")
                    st.exception(e)
                    st.stop()

            st.success("Se o e-mail estiver cadastrado, você receberá um código em instantes.")

    else:
        with st.form("reset_verify_form"):
            email = st.text_input("E-mail", placeholder="voce@exemplo.com")
            code = st.text_input("Código (6 dígitos)", placeholder="000000")
            new_pass = st.text_input("Nova senha", type="password")
            new_pass2 = st.text_input("Confirmar nova senha", type="password")
            ok = st.form_submit_button("Trocar senha")

        if ok:
            if new_pass != new_pass2:
                st.error("As senhas não coincidem.")
            elif len(new_pass) < 6:
                st.error("Use uma senha com pelo menos 6 caracteres.")
            else:
                if verify_reset_code(email, code):
                    set_user_password(email, new_pass)
                    st.success("Senha trocada com sucesso! Vá para a aba **Entrar**.")
                else:
                    st.error("Código inválido, expirado ou já utilizado.")

st.divider()

# =========================================================
# APP AFTER LOGIN
# =========================================================
user = st.session_state.user

if user:
    colA, colB = st.columns([3, 1])
    with colA:
        st.write(f"Logado como: **{user['name']}** ({'Cliente' if user['role']=='client' else 'Barbeiro'})")
    with colB:
        if st.button("Sair"):
            st.session_state.user = None
            st.rerun()

    st.divider()

    if user["role"] == "client":
        st.subheader("📅 Agendar horário")

        today = datetime.now(TZ).date()
        default_day = today
        while not is_working_day(default_day):
            default_day += timedelta(days=1)

        chosen_day = st.date_input("Selecione o dia:", value=default_day, min_value=today)

        if not is_working_day(chosen_day):
            st.warning("Atendimento somente **de segunda a sábado**. Selecione outro dia.")
            st.stop()

        slots = build_slots_for_day(chosen_day)
        occupied = get_occupied_start_isos_for_day(chosen_day)
        available = [s for s in slots if s.isoformat() not in occupied]

        st.write(f"**Horários disponíveis** em {chosen_day.strftime('%d/%m/%Y')}:")
        if not available:
            st.error("Sem horários disponíveis nesse dia.")
            st.stop()

        selected_dt = st.selectbox("Escolha um horário:", options=available, format_func=fmt_slot)
        service = st.text_input("Serviço (opcional)", placeholder="Ex: corte, barba, combo")

        if st.button("✅ Confirmar agendamento"):
            try:
                create_appointment(selected_dt, user["id"], service)
                st.success(f"✅ Agendado na {BRAND_NAME}: **{fmt_slot(selected_dt)}**")
                st.balloons()
                st.rerun()
            except sqlite3.IntegrityError:
                st.error("Esse horário acabou de ser reservado por outra pessoa. Atualize e escolha outro.")

        st.divider()
        st.markdown('<div class="kb-caption">💡 Dica: chegue 5 min antes. Em caso de atraso, o horário pode ser repassado.</div>', unsafe_allow_html=True)

    else:
        st.subheader("✂️ Agenda do barbeiro")

        view = st.radio("Visualização:", ["Hoje", "Próximos 7 dias", "Escolher data"], horizontal=True)
        now = datetime.now(TZ)

        if view == "Hoje":
            start_dt = datetime.combine(now.date(), time(0, 0), tzinfo=TZ)
            end_dt = start_dt + timedelta(days=1)
            title_range = now.date().strftime("%d/%m/%Y")

        elif view == "Próximos 7 dias":
            start_dt = datetime.combine(now.date(), time(0, 0), tzinfo=TZ)
            end_dt = start_dt + timedelta(days=7)
            title_range = f"{now.date().strftime('%d/%m/%Y')} até {(now.date()+timedelta(days=6)).strftime('%d/%m/%Y')}"

        else:
            d = st.date_input("Selecione a data:", value=now.date())
            start_dt = datetime.combine(d, time(0, 0), tzinfo=TZ)
            end_dt = start_dt + timedelta(days=1)
            title_range = d.strftime("%d/%m/%Y")

        st.write(f"### 💈 Agenda — **{title_range}**")

        rows = list_appointments_between(start_dt, end_dt)
        if not rows:
            st.success("Nenhum cliente agendado nesse período.")
        else:
            st.markdown("##### Clientes agendados")
            for (appt_id, start_iso, service, created_iso, client_name, client_email, client_phone, client_id) in rows:
                start_local = datetime.fromisoformat(start_iso).astimezone(TZ)
                with st.container(border=True):
                    st.write(f"**🕒 {start_local.strftime('%d/%m/%Y %H:%M')}**")
                    st.write(f"**Cliente:** {client_name}")
                    st.write(f"**E-mail:** {client_email}")
                    if client_phone:
                        st.write(f"**WhatsApp:** {client_phone}")
                    if service:
                        st.write(f"**Serviço:** {service}")

                    if st.button("🗑️ Cancelar", key=f"del_{appt_id}"):
                        delete_appointment(appt_id)
                        st.success("Agendamento cancelado.")
                        st.rerun()

        st.divider()
        st.markdown(
            '<div class="kb-caption">⚠️ Segurança: configure BARBER_EMAIL/BARBER_PASSWORD nos secrets/env e não use o padrão.</div>',
            unsafe_allow_html=True,
        )
else:
    st.info("Faça login para agendar ou acessar o painel do barbeiro.")
    st.markdown(
        '<div class="kb-caption">🔐 Senhas são armazenadas com hash (bcrypt). Reset usa código por e-mail com expiração.</div>',
        unsafe_allow_html=True,
    )

# =========================================================
# FOOTNOTE
# =========================================================
st.caption(
    "📌 Deploy: use secrets/env para SMTP e para a conta do barbeiro. "
    "Atenção: Streamlit Cloud pode não persistir SQLite entre restarts."
)