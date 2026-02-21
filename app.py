import os
import re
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

/* animated check */
.kb-checkwrap{display:flex;flex-direction:column;align-items:center;gap:8px;padding:18px 0;}
.kb-check{
  width:82px;height:82px;border-radius:999px;
  border:2px solid rgba(255,122,24,.35);
  background: rgba(255,122,24,.12);
  display:flex;align-items:center;justify-content:center;
  box-shadow:0 12px 28px rgba(0,0,0,.25);
}
.kb-check svg{width:44px;height:44px}
.kb-check path{
  stroke: #ff9a3d;
  stroke-width: 7;
  fill: none;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-dasharray: 100;
  stroke-dashoffset: 100;
  animation: kbDraw .6s ease-out forwards;
}
@keyframes kbDraw{
  to{ stroke-dashoffset: 0; }
}
.kb-checktext{font-weight:900}
</style>
""",
    unsafe_allow_html=True,
)

# =========================================================
# HELPERS
# =========================================================
def normalize_whatsapp(raw: str) -> str:
    """
    Retorna apenas dígitos. Ex: "(62) 9 9999-9999" -> "62999999999"
    """
    digits = re.sub(r"\D+", "", raw or "")
    return digits

def is_valid_br_whatsapp_digits(digits: str) -> bool:
    """
    Brasil: DDD (2) + número (8 ou 9).
    - Fixo: 10 dígitos (DDD + 8)
    - Cel: 11 dígitos (DDD + 9)
    Aqui aceitamos 10 ou 11.
    """
    if not digits:
        return False
    if len(digits) not in (10, 11):
        return False
    # DDD não pode começar com 0
    if digits[0] == "0" or digits[1] == "0":
        return False
    return True

def format_whatsapp(digits: str) -> str:
    """
    Formata para exibição: (DD) 9xxxx-xxxx ou (DD) xxxx-xxxx
    """
    d = digits or ""
    if len(d) == 11:
        return f"({d[0:2]}) {d[2]}{d[3:7]}-{d[7:11]}"
    if len(d) == 10:
        return f"({d[0:2]}) {d[2:6]}-{d[6:10]}"
    return digits

def whatsapp_link(digits: str) -> str:
    """
    wa.me link (sem +). Brasil: "55" + digits
    """
    d = normalize_whatsapp(digits)
    if not d:
        return ""
    return f"https://wa.me/55{d}"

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

def list_clients():
    with closing(get_conn()) as conn:
        rows = conn.execute("""
            SELECT id, name, email, phone, created_at_iso
            FROM users
            WHERE role='client'
            ORDER BY name COLLATE NOCASE ASC
        """).fetchall()
    return rows

def update_client(client_id: int, name: str, email: str, phone: str):
    with closing(get_conn()) as conn:
        conn.execute("""
            UPDATE users
            SET name = ?, email = ?, phone = ?
            WHERE id = ? AND role='client'
        """, (name.strip(), email.strip().lower(), phone.strip(), client_id))
        conn.commit()

def delete_client(client_id: int):
    with closing(get_conn()) as conn:
        conn.execute("DELETE FROM users WHERE id = ? AND role='client'", (client_id,))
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

def list_user_appointments(user_id: int):
    with closing(get_conn()) as conn:
        rows = conn.execute("""
            SELECT a.id, a.start_iso, a.service, a.created_at_iso
            FROM appointments a
            WHERE a.user_id = ?
            ORDER BY a.start_iso DESC
        """, (user_id,)).fetchall()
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
# SESSION
# =========================================================
if "user" not in st.session_state:
    st.session_state.user = None

if "just_booked" not in st.session_state:
    st.session_state.just_booked = False

if "just_booked_text" not in st.session_state:
    st.session_state.just_booked_text = ""

# =========================================================
# HERO
# =========================================================
st.markdown(
    f"""
<div class="kb-hero">
  <div class="kb-title">💈 {BRAND_NAME}</div>
  <div class="kb-sub">Faça login e agende seu horário ✂️🪒</div>
  <div class="kb-badges">
    <div class="kb-badge">🗓️ Seg–Sáb</div>
    <div class="kb-badge">⏰ 09:30–20:00</div>
  </div>
</div>
""",
    unsafe_allow_html=True,
)

# =========================================================
# AUTH UI (somente quando NÃO estiver logado)
# =========================================================
user = st.session_state.user

if not user:
    tabs = st.tabs(["Entrar", "Criar conta", "Esqueci a senha"])

    with tabs[0]:
        st.subheader("Entrar")
        with st.form("login_form"):
            email = st.text_input("E-mail", placeholder="voce@exemplo.com")
            password = st.text_input("Senha", type="password")
            ok = st.form_submit_button("Entrar")

        if ok:
            u = auth_user(email, password)
            if u:
                st.session_state.user = u
                st.success(f"Bem-vindo(a), {u['name']}!")
                st.rerun()
            else:
                st.error("E-mail ou senha inválidos.")

    with tabs[1]:
        st.subheader("Criar conta (cliente)")

        with st.form("signup_form"):
            name = st.text_input("Nome *", placeholder="Ex: João Silva")
            email = st.text_input("E-mail *", placeholder="voce@exemplo.com")
            phone_raw = st.text_input("WhatsApp com DDD *", placeholder="(62) 99999-9999")
            password = st.text_input("Senha *", type="password")
            password2 = st.text_input("Confirmar senha *", type="password")
            ok = st.form_submit_button("Criar conta")

        if ok:
            phone_digits = normalize_whatsapp(phone_raw)

            if not name.strip() or not email.strip() or not password:
                st.error("Preencha nome, e-mail e senha.")
            elif not is_valid_br_whatsapp_digits(phone_digits):
                st.error("WhatsApp inválido. Informe com DDD (ex: (62) 99999-9999).")
            elif password != password2:
                st.error("As senhas não coincidem.")
            elif len(password) < 6:
                st.error("Use uma senha com pelo menos 6 caracteres.")
            else:
                try:
                    create_user("client", name, email, phone_digits, password)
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
    st.info("Faça login para agendar ou acessar o painel do barbeiro.")
    st.stop()

# =========================================================
# APP AFTER LOGIN
# =========================================================
colA, colB = st.columns([3, 1])
with colA:
    st.write(f"Logado como: **{user['name']}** ({'Cliente' if user['role']=='client' else 'Barbeiro'})")
with colB:
    if st.button("Sair"):
        st.session_state.user = None
        st.session_state.just_booked = False
        st.session_state.just_booked_text = ""
        st.rerun()

st.divider()

# ======= CHECK ANIMATED CONFIRM (após agendar) =======
if st.session_state.just_booked:
    st.markdown(
        f"""
        <div class="kb-checkwrap">
          <div class="kb-check">
            <svg viewBox="0 0 52 52" aria-hidden="true">
              <path d="M14 27 L22 35 L38 18"></path>
            </svg>
          </div>
          <div class="kb-checktext">Agendamento confirmado ✅</div>
          <div class="kb-caption">{st.session_state.just_booked_text}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if st.button("Continuar"):
        st.session_state.just_booked = False
        st.session_state.just_booked_text = ""
        st.rerun()

    st.divider()

# =========================================================
# CLIENT VIEW
# =========================================================
if user["role"] == "client":
    client_tabs = st.tabs(["📅 Agendar", "🧾 Meus agendamentos"])

    with client_tabs[0]:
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
                st.session_state.just_booked = True
                st.session_state.just_booked_text = f"{BRAND_NAME} • {fmt_slot(selected_dt)}"
                st.rerun()
            except sqlite3.IntegrityError:
                st.error("Esse horário acabou de ser reservado por outra pessoa. Atualize e escolha outro.")

    with client_tabs[1]:
        st.subheader("🧾 Meus agendamentos")

        rows = list_user_appointments(user["id"])
        if not rows:
            st.info("Você ainda não tem agendamentos.")
        else:
            now = datetime.now(TZ)
            for appt_id, start_iso, service, created_iso in rows:
                start_local = datetime.fromisoformat(start_iso).astimezone(TZ)
                is_past = start_local < now

                with st.container(border=True):
                    st.write(f"**🕒 {start_local.strftime('%d/%m/%Y %H:%M')}**" + ("  _(passado)_" if is_past else ""))
                    if service:
                        st.write(f"**Serviço:** {service}")

                    if st.button("🗑️ Cancelar", key=f"client_del_{appt_id}"):
                        delete_appointment(appt_id)
                        st.success("Agendamento cancelado.")
                        st.rerun()

# =========================================================
# BARBER VIEW
# =========================================================
else:
    barber_tabs = st.tabs(["✂️ Agenda", "👥 Meus clientes"])

    with barber_tabs[0]:
        st.subheader("✂️ Agenda do barbeiro")

        today = datetime.now(TZ).date()
        chosen_day = st.date_input("Selecione o dia:", value=today)

        start_dt = datetime.combine(chosen_day, time(0, 0), tzinfo=TZ)
        end_dt = start_dt + timedelta(days=1)
        st.write(f"### 💈 Agenda — **{chosen_day.strftime('%d/%m/%Y')}**")

        rows = list_appointments_between(start_dt, end_dt)
        if not rows:
            st.success("Nenhum cliente agendado nesse dia.")
        else:
            for (appt_id, start_iso, service, created_iso, client_name, client_email, client_phone, client_id) in rows:
                start_local = datetime.fromisoformat(start_iso).astimezone(TZ)
                phone_digits = normalize_whatsapp(client_phone or "")
                wpp = whatsapp_link(phone_digits) if phone_digits else ""

                with st.container(border=True):
                    st.write(f"**🕒 {start_local.strftime('%H:%M')}**")
                    st.write(f"**Cliente:** {client_name}")
                    st.write(f"**E-mail:** {client_email}")

                    if phone_digits:
                        col1, col2 = st.columns([3, 1])
                        with col1:
                            st.write(f"**WhatsApp:** {format_whatsapp(phone_digits)}")
                        with col2:
                            st.markdown(
                                f'<div style="padding-top:6px"><a href="{wpp}" target="_blank" style="text-decoration:none">💬 WhatsApp</a></div>',
                                unsafe_allow_html=True,
                            )

                    if service:
                        st.write(f"**Serviço:** {service}")

                    if st.button("🗑️ Cancelar", key=f"barber_del_{appt_id}"):
                        delete_appointment(appt_id)
                        st.success("Agendamento cancelado.")
                        st.rerun()

    with barber_tabs[1]:
        st.subheader("👥 Meus clientes")

        clients = list_clients()
        if not clients:
            st.info("Nenhum cliente cadastrado ainda.")
        else:
            st.caption("Você pode editar os dados do cliente ou excluir (isso remove também os agendamentos dele).")

            for (cid, cname, cemail, cphone, ccreated) in clients:
                phone_digits = normalize_whatsapp(cphone or "")
                wpp = whatsapp_link(phone_digits) if phone_digits else ""

                with st.expander(f"{cname} — {cemail}", expanded=False):
                    st.write(f"**ID:** {cid}")
                    if phone_digits:
                        colw1, colw2 = st.columns([3, 1])
                        with colw1:
                            st.write(f"**WhatsApp:** {format_whatsapp(phone_digits)}")
                        with colw2:
                            st.markdown(
                                f'<div style="padding-top:6px"><a href="{wpp}" target="_blank" style="text-decoration:none">💬 WhatsApp</a></div>',
                                unsafe_allow_html=True,
                            )
                    else:
                        st.write("**WhatsApp:** (não informado)")

                    st.divider()

                    with st.form(f"edit_client_{cid}"):
                        new_name = st.text_input("Nome", value=cname, key=f"nm_{cid}")
                        new_email = st.text_input("E-mail", value=cemail, key=f"em_{cid}")
                        new_phone_raw = st.text_input(
                            "WhatsApp com DDD",
                            value=format_whatsapp(phone_digits) if phone_digits else "",
                            key=f"ph_{cid}",
                            placeholder="(62) 99999-9999",
                        )

                        colx, coly = st.columns([2, 1])
                        with colx:
                            save = st.form_submit_button("💾 Salvar alterações")
                        with coly:
                            delete = st.form_submit_button("🗑️ Excluir cliente")

                    if save:
                        nd = normalize_whatsapp(new_phone_raw)
                        if not new_name.strip() or not new_email.strip():
                            st.error("Nome e e-mail são obrigatórios.")
                        elif nd and not is_valid_br_whatsapp_digits(nd):
                            st.error("WhatsApp inválido. Informe com DDD (ex: (62) 99999-9999).")
                        else:
                            try:
                                update_client(cid, new_name, new_email, nd)
                                st.success("Cliente atualizado.")
                                st.rerun()
                            except sqlite3.IntegrityError:
                                st.error("Esse e-mail já está em uso por outro usuário.")
                            except Exception as e:
                                st.error(f"Erro ao atualizar: {e}")

                    if delete:
                        delete_client(cid)
                        st.success("Cliente excluído.")
                        st.rerun()
