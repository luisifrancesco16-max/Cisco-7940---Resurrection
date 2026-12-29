#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""
Gestore telefoni Cisco 7940/7960 (firmware SIP) - con interfaccia grafica.
Contiene TFTP + SIP + SNTP + provisioning automatico + suonerie personalizzate.
Avvio:  sudo python3 cisco_voip_gui.py   (Windows: prompt come amministratore)
Con argomenti funziona anche da riga di comando (--help).
"""
import argparse
import warnings

warnings.filterwarnings("ignore", category=DeprecationWarning)     # avvisi di librerie (piper, Pillow) senza effetto sul funzionamento
import hashlib
import os
import math
import ipaddress
import json
import logging
import re
import random
import secrets
import shlex
import signal
import select
import socket
import struct
import subprocess
import shutil
import tempfile
import sys
import threading
import time
import wave
from pathlib import Path
from xml.sax.saxutils import escape

FROZEN = bool(getattr(sys, "frozen", False))     # True quando gira come .exe (PyInstaller)
if FROZEN and getattr(sys, "stdout", None) is None:     # exe senza finestra nera: print() e log su console non devono dare errore
    sys.stdout = sys.stderr = open(os.devnull, "w")
BASE = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
CFG_PATH = BASE / "config.json"
LOG_PATH = BASE / "cisco_voip.log"
PID_PATH = BASE / "cisco_voip.pid"
STATUS_PATH = BASE / "status.json"
REBOOT_PATH = BASE / "reboot_request.json"
ALARM_PATH = BASE / "alarm_request.json"
TFTP_DIR = BASE / "tftp"
CUSTOM_WALL = BASE / "custom" / "wallpapers"
CUSTOM_RING = BASE / "custom" / "ringtones"
CUSTOM_IDLE = BASE / "custom" / "idle"
CUSTOM_LOGO = BASE / "custom" / "logo"
PROG_VERSION = "2026-12-29-logo"
CUSTOM_MOH = BASE / "custom" / "moh"
IMG_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
AUD_EXT = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac"}

DEFAULTS = {
    "server_ip": "auto",
    "auto_provision": True,        # assegna un interno ai telefoni sconosciuti
    "first_extension": 101,
    "timezone_xml": "Central European Standard/Daylight Time",   # 7941/7961/7970...
    "timezone_cnf": "CET",                                       # 7940/7960
    "enable_sntp": True,
    "piper_model": "",             # voce Piper (es. it_IT-paola-medium oppure percorso del file .onnx); vuoto = voce di sistema
    "voice_speed": 0.95,           # velocita' della voce Piper (1.0 = normale, 0.9 = piu' lenta, 1.1 = piu' veloce)
    "voice_pause": 0.35,           # pausa in secondi tra una frase e l'altra
    "voice_polish": True,          # filtra e livella la voce per renderla piu' chiara al telefono
    "trunk": {                     # linea esterna: account SIP di un provider (Ehiweb, Messagenet, Zadarma, ...)
        "enabled": False, "name": "Linea esterna", "server": "", "port": 5060, "user": "", "auth_user": "",
        "password": "", "realm": "", "number": "", "prefix": "9", "expires": 120, "inbound": "101",
    },
    "intercom_enabled": True,      # interfono: 7 + interno = il telefono risponde da solo in vivavoce
    "intercom_prefix": "7",
    "page_all_enabled": True,          # annuncio a tutti gli interfoni (chiamata a page_all_code)
    "page_all_code": "700",
    "page_all_chime": True,            # jingle prima della voce
    "page_all_jingle": "tre_note",     # tre_note | din_don | gong | salita | file
    "page_all_file": "",               # file del jingle personalizzato
    "second_line": "interfono",        # linea 2: "interfono" (numero 7+interno, risposta automatica), "doppia" (stesso interno) o "no"
    "intercom_autoanswer_cfg": False,   # scrive auto_answer nella configurazione dei telefoni (serve al 7940)
    "softphone": {"enabled": False, "ext": "110", "password": "", "in_dev": "", "out_dev": ""},   # telefono nel programma
    "voicemail_enabled": True,     # segreteria: se un interno non risponde / e' occupato / spento, registra un messaggio
    "voicemail_ext": "90",         # numero del tasto Messages del telefono: riascolta i messaggi
    "voicemail_timeout": 25,       # secondi di squillo prima che risponda la segreteria
    "voicemail_max": 90,           # durata massima di un messaggio (secondi)
    "voicemail_greeting": "",      # saluto personalizzato (vuoto = "Ha raggiunto la segreteria dell'interno ...")
    "piper_dir": "",               # cartella dove sono scaricate le voci (vuoto = cartella del programma)
    "piper_exe": "",               # facoltativo: percorso di piper.exe (altrimenti usa py -m piper)
    "info_music": True,            # musica di sottofondo durante le linee informative (usa la musica d'attesa)
    "info_enabled": True,          # linee informative: chiami l'interno e una voce legge notizie, meteo, ora
    "info_exts": {"news": "81", "weather": "82", "time": "83", "music": "84"},
    "alarms": [],                  # sveglie: [{"ext": "101", "time": "06:30", "days": [0,1,2,3,4], "text": "", "enabled": true}]
    "alarm_attempts": 3,           # quante volte riprova se nessuno risponde
    "alarm_retry_min": 5,          # minuti tra un tentativo e l'altro
    "alarm_repeat": 2,             # quante volte ripete il messaggio vocale
    "services_enabled": True,      # tasto Servizi del telefono: rubrica, meteo, notizie
    "weather_city": "Roma",
    "news_feeds": [{"name": "ANSA", "url": "https://www.ansa.it/sito/ansait_rss.xml"}],
    "sync_image": "*",             # versione nel syncinfo.xml: "*", "auto" (quella del firmware importato) o es. P0S3-08-12-00
    "reboot_variant": 0,           # 0 Event: check-sync | 1 + Subscription-State | 2 reboot_now | 3 check-sync;reboot=true
    "http_port": 8080,             # server web per immagine a telefono inattivo e rubrica
    "idle_enabled": True,          # mostra un'immagine (custom/idle) quando il telefono e' inattivo
    "idle_timeout": 60,            # secondi di inattivita' prima di mostrarla
    "idle_invert": False,          # True se i toni risultano invertiti sul display
    "directory_url_enabled": True, # rubrica interni sul tasto Directories (non verificato su tutti i firmware)
    "moh_enabled": True,           # musica d'attesa (l'audio di tutte le chiamate passa dal PC)
    "directory_ext": "0",          # interno che legge l'elenco degli interni ("" = disattivato)
    "tts_command": "",             # comando voce personalizzato, es.: piper ... --output_file {out}  (testo su stdin non gestito: usa {text})
    "extra_sip_lines": [],         # righe aggiuntive da scrivere in SIPDefault.cnf
    "peers": [],                   # altre case: [{"prefix": "2", "host": "100.x.y.z", "port": 5060}]
    "relay_g711_only": True,       # nelle chiamate con relay offri solo G.711 (i Cisco 7940 non capiscono opus & co.)
    "relay_mode": "auto",          # auto = relay audio solo per client Tailscale (100.64.0.0/10); always / off
    "ring_max_sec": 5,             # durata massima delle suonerie in secondi (documentazione Cisco: 2 s; prova se il telefono regge di piu')
    "stop_w32time": True,          # Windows: ferma "Ora di Windows" (da amministratore) per usare questo PC come server orario
    "serve_xml": True,             # False = "modalita' classica 7940": non serve SEP<MAC>.cnf.xml
    "phones": {},                  # "0019AABBCCDD": {"ext": "101", "name": "Ufficio", "password": "..."}
}
CFG = {}
CFG_LOCK = threading.Lock()
SERVER_IP = "127.0.0.1"
NTP_FALLBACK = "162.159.200.1"   # time.cloudflare.com: usato se la porta 123 del PC e' occupata (es. Ora di Windows)
NTP_OVERRIDE = None


def ntp_ip():
    return NTP_OVERRIDE or SERVER_IP


def sntp_failed(e):
    """La porta 123 e' occupata: i telefoni useranno un server orario pubblico invece di questo PC."""
    global NTP_OVERRIDE
    NTP_OVERRIDE = str(CFG.get("ntp_fallback") or NTP_FALLBACK)
    log.warning("Porta 123 occupata (%s). Servizio Ora di Windows attivo? I telefoni useranno il server orario %s "
                "(serve Internet sul telefono). Per usare questo PC avvia il programma da un prompt come amministratore: "
                "ferma da solo il servizio Ora di Windows e lo riaccende alla chiusura.", e,
                NTP_OVERRIDE)
log = logging.getLogger("cisco")


# --------------------------------------------------------------------------- config
_CFG_MTIME = 0.0


def load_cfg():
    global _CFG_MTIME
    c = {}
    if CFG_PATH.exists():
        c = json.loads(CFG_PATH.read_text("utf-8"))
        _CFG_MTIME = CFG_PATH.stat().st_mtime
    for k, v in DEFAULTS.items():
        c.setdefault(k, v)
    if not c.get("_ic_auto_v2"):          # una tantum: con auto_answer attivo i telefoni rispondevano da soli a OGNI chiamata
        c["intercom_autoanswer_cfg"] = False
        c["_ic_auto_v2"] = True
    return c


def save_cfg():
    global _CFG_MTIME
    tmp = CFG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(CFG, indent=2, ensure_ascii=False), "utf-8")
    tmp.replace(CFG_PATH)
    _CFG_MTIME = CFG_PATH.stat().st_mtime


def reload_cfg_if_changed():
    """Rilegge config.json se e' stato modificato da un altro programma (es. la finestra di gestione)."""
    global _CFG_MTIME
    try:
        mt = CFG_PATH.stat().st_mtime
    except OSError:
        return False
    if mt == _CFG_MTIME:
        return False
    try:
        new = load_cfg()
    except Exception as e:  # noqa
        log.warning("config.json non leggibile (%s): tengo la configurazione in uso", e)
        _CFG_MTIME = mt
        return False
    with CFG_LOCK:
        CFG.clear()
        CFG.update(new)
    log.info("Configurazione ricaricata da config.json")
    return True


def request_reboot(sip, exts=None):
    """Riavvia i telefoni: direttamente se il server e' in questo processo, altrimenti tramite il server in background."""
    if sip is not None:
        return sip.reboot_phones(exts)
    if read_status() is None:
        return None
    REBOOT_PATH.write_text(json.dumps({"exts": exts or []}), "utf-8")
    return []


def process_reboot_request(sip):
    try:
        d = json.loads(REBOOT_PATH.read_text("utf-8"))
        REBOOT_PATH.unlink(missing_ok=True)
    except (OSError, ValueError):
        return
    sip.reboot_phones(d.get("exts") or None)


def write_status(sip):
    """Scrive status.json: la finestra di gestione lo legge per mostrare i telefoni registrati."""
    try:
        now = time.time()
        reg = {e: {"ip": r["addr"][0], "exp": r["exp"]} for e, r in list(sip.reg.items()) if r["exp"] > now}
        tmp = STATUS_PATH.with_suffix(".tmp")
        tr = getattr(sip, "trunk", None)
        tmp.write_text(json.dumps({"t": now, "reg": reg, "trunk": [bool(tr and tr.registered), tr.status if tr else ""]}), "utf-8")
        tmp.replace(STATUS_PATH)
    except Exception:  # noqa
        pass


def read_trunk_status(max_age=15):
    try:
        d = json.loads(STATUS_PATH.read_text("utf-8"))
        if time.time() - d["t"] <= max_age and d.get("trunk"):
            return d["trunk"]
    except Exception:  # noqa
        pass
    return None


def read_status(max_age=15):
    """Dizionario {interno: {"addr": (ip, 0), "exp": ts}} se un server in background e' attivo, altrimenti None."""
    try:
        d = json.loads(STATUS_PATH.read_text("utf-8"))
        if time.time() - d["t"] > max_age:
            return None
        return {e: {"addr": (r["ip"], 0), "exp": r["exp"]} for e, r in d["reg"].items()}
    except Exception:  # noqa
        return None


def norm_mac(s):
    return re.sub(r"[^0-9A-F]", "", s.upper())


def next_ext():
    used = {int(p["ext"]) for p in CFG["phones"].values() if str(p["ext"]).isdigit()}
    e = int(CFG["first_extension"])
    while e in used:
        e += 1
    return e


def get_phone(mac):
    with CFG_LOCK:
        ph = CFG["phones"].get(mac)
        if ph or not CFG.get("auto_provision"):
            return ph
        ext = next_ext()
        ph = {"ext": str(ext), "name": f"Telefono {ext}", "password": secrets.token_hex(4)}
        CFG["phones"][mac] = ph
        save_cfg()
        log.info("NUOVO TELEFONO %s -> interno %s (salvato in config.json)", mac, ext)
        return ph


def detect_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def safe_name(stem):
    return re.sub(r"[^A-Za-z0-9_-]", "_", stem)[:20] or "x"


# --------------------------------------------------------------------------- firmware
def detect_firmware():
    """Cerca il firmware SIP nella cartella tftp. Ritorna (load_79x1, load_79x0)."""
    sip79x1 = p0s3 = None
    if TFTP_DIR.is_dir():
        for p in sorted(TFTP_DIR.iterdir()):
            n = p.name
            if n.lower().endswith(".loads") and n.upper().startswith("SIP"):
                sip79x1 = p.stem
            if re.match(r"^P[0O]S3.*\.(sbn|bin|sb2)$", n, re.I) and not p0s3:
                p0s3 = p.stem
    return sip79x1, p0s3


# --------------------------------------------------------------------------- generatori di configurazione
def gen_sep_xml(ph, load):
    ip = SERVER_IP
    name, ext = escape(ph["name"]), escape(ph["ext"])
    load_tag = f"<loadInformation>{escape(load)}</loadInformation>" if load else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<device>
  <deviceProtocol>SIP</deviceProtocol>
  <sshUserId>cisco</sshUserId>
  <sshPassword>cisco</sshPassword>
  <devicePool>
    <dateTimeSetting>
      <dateTemplate>D/M/Y</dateTemplate>
      <timeZone>{escape(CFG['timezone_xml'])}</timeZone>
      <ntps><ntp><name>{ntp_ip()}</name><ntpMode>Unicast</ntpMode></ntp></ntps>
    </dateTimeSetting>
    <callManagerGroup><members><member priority="0"><callManager>
      <name>{ip}</name>
      <ports><ethernetPhonePort>2000</ethernetPhonePort><sipPort>5060</sipPort><securedSipPort>5061</securedSipPort></ports>
      <processNodeName>{ip}</processNodeName>
    </callManager></member></members></callManagerGroup>
  </devicePool>
  <sipProfile>
    <sipProxies>
      <backupProxy></backupProxy><backupProxyPort>5060</backupProxyPort>
      <emergencyProxy></emergencyProxy><emergencyProxyPort>5060</emergencyProxyPort>
      <outboundProxy></outboundProxy><outboundProxyPort>5060</outboundProxyPort>
      <registerWithProxy>true</registerWithProxy>
    </sipProxies>
    <sipCallFeatures>
      <cnfJoinEnabled>true</cnfJoinEnabled>
      <rfc2543Hold>false</rfc2543Hold>
      <callHoldRingback>2</callHoldRingback>
      <localCfwdEnable>true</localCfwdEnable>
      <semiAttendedTransfer>true</semiAttendedTransfer>
      <anonymousCallBlock>2</anonymousCallBlock>
      <callerIdBlocking>2</callerIdBlocking>
      <dndControl>0</dndControl>
      <remoteCcEnable>true</remoteCcEnable>
    </sipCallFeatures>
    <sipStack>
      <sipInviteRetx>6</sipInviteRetx><sipRetx>10</sipRetx>
      <timerInviteExpires>180</timerInviteExpires>
      <timerRegisterExpires>3600</timerRegisterExpires><timerRegisterDelta>5</timerRegisterDelta>
      <timerKeepAliveExpires>120</timerKeepAliveExpires>
      <timerSubscribeExpires>120</timerSubscribeExpires><timerSubscribeDelta>5</timerSubscribeDelta>
      <timerT1>500</timerT1><timerT2>4000</timerT2>
      <maxRedirects>70</maxRedirects><remotePartyID>false</remotePartyID><userInfo>None</userInfo>
    </sipStack>
    <autoAnswerTimer>1</autoAnswerTimer>
    <autoAnswerAltBehavior>false</autoAnswerAltBehavior>
    <autoAnswerOverride>true</autoAnswerOverride>
    <transferOnhookEnabled>false</transferOnhookEnabled>
    <enableVad>false</enableVad>
    <preferredCodec>none</preferredCodec>
    <dtmfAvtPayload>101</dtmfAvtPayload>
    <dtmfDbLevel>3</dtmfDbLevel>
    <dtmfOutofBand>avt</dtmfOutofBand>
    <kpml>3</kpml>
    <phoneLabel>{name}</phoneLabel>
    <stutterMsgWaiting>0</stutterMsgWaiting>
    <callStats>false</callStats>
    <offhookToFirstDigitTimer>15000</offhookToFirstDigitTimer>
    <startMediaPort>16384</startMediaPort>
    <stopMediaPort>32766</stopMediaPort>
    <sipLines>
      <line button="1">
        <featureID>9</featureID>
        <featureLabel>{name}</featureLabel>
        <proxy>USECALLMANAGER</proxy>
        <port>5060</port>
        <name>{ext}</name>
        <displayName>{name}</displayName>
        <autoAnswer><autoAnswerEnabled>2</autoAnswerEnabled></autoAnswer>
        <callWaiting>3</callWaiting>
        <authName>{ext}</authName>
        <authPassword>{escape(ph['password'])}</authPassword>
        <sharedLine>false</sharedLine>
        <messageWaitingLampPolicy>1</messageWaitingLampPolicy>
        <messagesNumber></messagesNumber>
        <ringSettingIdle>4</ringSettingIdle>
        <ringSettingActive>5</ringSettingActive>
        <contact>{ext}</contact>
        <forwardCallInfoDisplay>
          <callerName>true</callerName><callerNumber>false</callerNumber>
          <redirectedNumber>false</redirectedNumber><dialedNumber>true</dialedNumber>
        </forwardCallInfoDisplay>
      </line>
    </sipLines>
    <voipControlPort>5060</voipControlPort>
    <dscpForAudio>184</dscpForAudio>
    <ringSettingBusyStationPolicy>0</ringSettingBusyStationPolicy>
  </sipProfile>
  <commonProfile>
    <phonePassword></phonePassword>
    <backgroundImageAccess>true</backgroundImageAccess>
    <callLogBlfEnabled>2</callLogBlfEnabled>
  </commonProfile>
  {load_tag}
  <vendorConfig>
    <disableSpeaker>false</disableSpeaker>
    <disableSpeakerAndHeadset>false</disableSpeakerAndHeadset>
    <pcPort>0</pcPort>
    <settingsAccess>1</settingsAccess>
    <garp>0</garp>
    <voiceVlanAccess>0</voiceVlanAccess>
    <videoCapability>0</videoCapability>
    <webAccess>0</webAccess>
    <loggingDisplay>1</loggingDisplay>
  </vendorConfig>
  <versionStamp>{int(time.time())}</versionStamp>
  <transportLayerProtocol>2</transportLayerProtocol>
</device>
"""


SYNC_FETCH = {}          # quando un telefono ha letto syncinfo.xml (per la diagnostica del riavvio)


def sync_value(bump=False):
    """Numero di 'sincronizzazione': il telefono si riavvia dopo un NOTIFY check-sync solo se il valore in
    syncinfo.xml e' diverso da quello che ha ricevuto nella configurazione (parametro 'sync')."""
    with CFG_LOCK:
        cur = int(CFG.get("sync_value") or 0)
        if bump or not cur:
            cur = max(cur + 1, int(time.time()))
            CFG["sync_value"] = cur
            save_cfg()
        return cur


def gen_syncinfo(p0s3):
    # formato dalla guida Cisco SIP 7960/40: <IMAGE VERSION="versione o *" SYNC="numero"/>
    ver = str(CFG.get("sync_image") or "*")       # "*" = qualsiasi; oppure la versione esatta, es. P0S3-08-12-00
    if ver.lower() == "auto" and p0s3:
        ver = p0s3
    elif ver.lower() == "auto":
        ver = "*"
    el = f'<IMAGE VERSION="{ver}" SYNC="{sync_value()}"/>'
    fmt = int(CFG.get("sync_format", 0))
    if fmt == 1:                                  # con intestazione XML e un elemento radice
        return f'<?xml version="1.0"?>\n<SYNC>\n{el}\n</SYNC>\n'
    if fmt == 2:                                  # come la prima versione che ho provato
        return f'<?xml version="1.0"?>\n<SYNCINFO>\n  {el}\n</SYNCINFO>\n'
    return el + "\n"


def gen_sip_default(p0s3):
    img = f"image_version: {p0s3}\n" if p0s3 else ""
    img += f"sync: {sync_value()}\n"
    return f"""; SIPDefault.cnf generato da cisco_voip.py
{img}proxy1_address: {SERVER_IP}
proxy1_port: 5060
proxy_register: 1
timer_register_expires: 3600
ntp_mode: unicast
ntp_server: {ntp_ip()}
time_zone: {CFG['timezone_cnf']}
time_format_24hr: 1
date_format: D/M/Y
nat_enable: 0
voip_control_port: 5060
start_media_port: 16384
end_media_port: 32766
preferred_codec: g711ulaw
dtmf_avt_payload: 101
enable_vad: 0
call_waiting: 1
{extra_sip_cnf()}"""


def extra_sip_cnf():
    out = []
    base = f"http://{SERVER_IP}:{CFG.get('http_port', 8080)}"
    if logo_images():                                       # logo della schermata iniziale (al posto del logo Cisco)
        out.append(f"logo_url: {base}/logo.bmp")      # senza virgolette, come le altre URL che il telefono gia' legge
    if CFG.get("idle_enabled", True) and idle_images():
        out.append(f"idle_url: {base}/idle.xml")
        out.append(f"idle_timeout: {int(CFG.get('idle_timeout', 60))}")
    if CFG.get("intercom_enabled", True) and CFG.get("intercom_autoanswer_cfg", False):
        out.append("auto_answer: 1")
    if CFG.get("directory_url_enabled", True):
        out.append(f"directory_url: {base}/directory.xml")
    if CFG.get("voicemail_enabled", True) and str(CFG.get("voicemail_ext", "")).strip():
        out.append(f"messages_uri: {str(CFG['voicemail_ext']).strip()}")
    if CFG.get("services_enabled", True):
        out.append(f"services_url: {base}/services.xml")
    out += [str(x) for x in CFG.get("extra_sip_lines", [])]
    return "".join(x + "\n" for x in out)


def gen_sip_mac(ph):
    return f"""; SIP<MAC>.cnf generato da cisco_voip.py
line1_name: {ph['ext']}
line1_shortname: {ph['ext']}
line1_displayname: {ph['name']}
line1_authname: {ph['ext']}
line1_password: {ph['password']}
{second_line_cnf(ph)}phone_label: {ph['name']}
"""


def second_line_cnf(ph):
    """Linea 2. 'interfono': numero 7+interno con risposta automatica solo su quella linea; 'doppia': stesso interno (due chiamate insieme)."""
    mode = CFG.get("second_line", "interfono")
    if mode is True:
        mode = "doppia"
    if mode == "doppia":
        num, label = ph["ext"], ph["name"]
    elif mode == "interfono":
        num, label = str(CFG.get("intercom_prefix", "7")) + ph["ext"], "Interfono"
    else:
        return ""
    out = (f"line2_name: {num}\nline2_shortname: {num}\nline2_displayname: {label}\n"
           f"line2_authname: {num}\nline2_password: {ph['password']}\n")
    if mode == "interfono":
        out += "line2_autoanswer: 1\nauto_answer2: 1\n"          # il nome esatto del parametro non e' documentato: provo i piu' probabili
    return out


# --------------------------------------------------------------------------- TFTP
def find_file(rel):
    cur = TFTP_DIR
    for part in [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]:
        if part == ".." or not cur.is_dir():
            return None
        match = None
        for c in cur.iterdir():
            if c.name == part:
                match = c
                break
            if c.name.lower() == part.lower():
                match = c
        if match is None:
            return None
        cur = match
    return cur if cur.is_file() else None


_HINTED = set()


def tftp_resolve(name):
    """Ritorna (bytes, descrizione) oppure (None, motivo)."""
    low = name.replace("\\", "/").lower().split("/")[-1]
    sip79x1, p0s3 = detect_firmware()
    m = re.match(r"^sep([0-9a-f]{12})\.cnf\.xml$", low)
    if m:
        if not CFG.get("serve_xml", True):
            return None, "config XML disattivata (modalita' classica 7940)"
        mac = m.group(1).upper()
        ph = get_phone(mac)
        if ph:
            load = sip79x1 or p0s3   # i 7940/7960 con firmware SCCP 8.x chiedono la config XML e prendono il load da qui
            if not load and mac not in _HINTED:
                _HINTED.add(mac)
                log.warning("Il telefono %s usa ancora firmware SCCP (chiede la config XML): senza firmware SIP "
                            "in tftp/ non potra' mai registrarsi. Importa il firmware SIP dal tab Firmware.", mac)
            return gen_sep_xml(ph, load).encode(), f"config generata (interno {ph['ext']})"
        return None, "telefono sconosciuto e auto_provision spento"
    m = re.match(r"^sip([0-9a-f]{12})\.cnf$", low)
    if m:
        ph = get_phone(m.group(1).upper())
        if ph:
            return gen_sip_mac(ph).encode(), f"config generata (interno {ph['ext']})"
        return None, "telefono sconosciuto e auto_provision spento"
    if low == "syncinfo.xml":
        SYNC_FETCH["t"] = time.time()
        return gen_syncinfo(p0s3).encode(), f"sync {sync_value()}"
    if low == "sipdefault.cnf":
        SYNC_FETCH["boot"] = time.time()          # un telefono che riparte rilegge subito la configurazione
        txt = gen_sip_default(p0s3)
        lg = re.search(r"^logo_url: (.*)$", txt, re.M)
        return txt.encode(), "config generata | " + (f"LOGO: {lg.group(1)}" if lg else
                                                      f"LOGO: nessuno (cartella {CUSTOM_LOGO}: {len(logo_images())} immagini)")
    if low == "os79xx.txt":
        if p0s3:
            return (p0s3 + "\r\n").encode(), f"load {p0s3}"
        return None, "nessun firmware P0S3*.sbn/bin in tftp/ (il telefono tiene il suo)"
    f = find_file(name)
    if f:
        return f.read_bytes(), "file"
    return None, "NON TROVATO in tftp/"


class TftpServer(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True)
        self.port = port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("0.0.0.0", port))

    def stop(self):
        self.running = False
        try:
            self.join(2)
        except RuntimeError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    def run(self):
        self.running = True
        self.sock.settimeout(1)
        while self.running:
            try:
                data, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if len(data) < 4:
                continue
            op = struct.unpack("!H", data[:2])[0]
            if op == 1:
                threading.Thread(target=self.rrq, args=(data, addr), daemon=True).start()
            elif op == 2:
                self.sock.sendto(struct.pack("!HH", 5, 2) + b"Sola lettura\0", addr)

    def rrq(self, data, addr):
        try:
            parts = data[2:].split(b"\0")
            name = parts[0].decode("utf-8", "replace")
            opts = {}
            rest = parts[2:]
            for i in range(0, len(rest) - 1, 2):
                opts[rest[i].decode().lower()] = rest[i + 1].decode()
            content, info = tftp_resolve(name)
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("0.0.0.0", 0))
            if content is None:
                log.warning("TFTP %-15s chiede %-32s -> %s", addr[0], name, info)
                s.sendto(struct.pack("!HH", 5, 1) + b"File not found\0", addr)
                s.close()
                return
            bs = 512
            oack = b""
            if "blksize" in opts:
                bs = max(8, min(int(opts["blksize"]), 1468))
                oack += b"blksize\0" + str(bs).encode() + b"\0"
            if "tsize" in opts:
                oack += b"tsize\0" + str(len(content)).encode() + b"\0"
            if "timeout" in opts:
                oack += b"timeout\0" + opts["timeout"].encode() + b"\0"
            if oack:
                if not self.wait_ack(s, addr, struct.pack("!H", 6) + oack, 0):
                    s.close()
                    return
            ok = self.send_blocks(s, addr, content, bs)
            log.info("TFTP %-15s <- %-32s %s (%d B) %s", addr[0], name, info, len(content),
                     "OK" if ok else "INTERROTTO")
            s.close()
        except Exception as e:  # noqa
            log.error("TFTP errore: %s", e)

    @staticmethod
    def wait_ack(s, addr, pkt, blk):
        for _ in range(6):
            s.sendto(pkt, addr)
            deadline = time.time() + 2
            while time.time() < deadline:
                s.settimeout(max(0.05, deadline - time.time()))
                try:
                    r, a = s.recvfrom(1024)
                except socket.timeout:
                    break
                if a != addr or len(r) < 4:
                    continue
                op, n = struct.unpack("!HH", r[:4])
                if op == 5:
                    return False
                if op == 4 and n == (blk & 0xFFFF):
                    return True
        return False

    def send_blocks(self, s, addr, data, bs):
        for blk in range(1, len(data) // bs + 2):
            chunk = data[(blk - 1) * bs: blk * bs]
            if not self.wait_ack(s, addr, struct.pack("!HH", 3, blk & 0xFFFF) + chunk, blk):
                return False
        return True


# --------------------------------------------------------------------------- SNTP
_W32_STOPPED = []


def free_ntp_port(port):
    """Su Windows ferma 'Ora di Windows' (serve il prompt come amministratore) cosi' la porta 123 si libera.
    Alla chiusura del programma il servizio viene riacceso."""
    if os.name != "nt" or port != 123 or not CFG.get("stop_w32time", True) or not is_admin():
        return False
    try:
        r = subprocess.run(["net", "stop", "w32time", "/y"], capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    time.sleep(1.0)
    if r.returncode != 0 and b"3521" not in r.stdout + r.stderr:      # 3521 = servizio non avviato
        return False
    if not _W32_STOPPED:
        _W32_STOPPED.append(True)
        import atexit
        atexit.register(restore_w32time)
    return True


def restore_w32time():
    if _W32_STOPPED:
        _W32_STOPPED.clear()
        try:
            subprocess.run(["net", "start", "w32time"], capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass


class SntpServer(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.seen = {}
        try:
            self.sock.bind(("0.0.0.0", port))
        except OSError as first:
            # su Windows "Ora di Windows" occupa 0.0.0.0:123; un indirizzo preciso con SO_REUSEADDR spesso passa lo stesso
            self.sock.close()
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                self.sock.bind((SERVER_IP, port))
                log.info("SNTP: porta %s gia' usata da un altro programma, mi collego solo a %s", port, SERVER_IP)
            except OSError:
                self.sock.close()
                if not free_ntp_port(port):
                    raise first
                self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    self.sock.bind(("0.0.0.0", port))
                except OSError:
                    self.sock.close()
                    raise first
                log.info("SNTP: fermato il servizio Ora di Windows, ora il server orario e' questo PC")

    def stop(self):
        self.running = False
        try:
            self.join(2)
        except RuntimeError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    def run(self):
        self.running = True
        self.sock.settimeout(1)
        while self.running:
            try:
                req, addr = self.sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                return
            if len(req) < 48:
                continue
            if time.time() - self.seen.get(addr[0], 0) > 3600:
                self.seen[addr[0]] = time.time()
                log.info("SNTP %s chiede l'ora: risposto", addr[0])
            now = time.time() + 2208988800
            sec, frac = int(now), int((now % 1) * 2 ** 32)
            vn = (req[0] >> 3) & 7 or 3
            pkt = bytearray(48)
            pkt[0] = (vn << 3) | 4
            pkt[1] = 2
            pkt[2] = req[2]
            pkt[3] = 0xEC
            pkt[12:16] = b"LOCL"
            pkt[16:24] = struct.pack("!II", sec, frac)
            pkt[24:32] = req[40:48]
            pkt[32:40] = struct.pack("!II", sec, frac)
            pkt[40:48] = struct.pack("!II", sec, frac)
            self.sock.sendto(bytes(pkt), addr)


# --------------------------------------------------------------------------- SCCP (solo diagnostica)
SCCP_TYPES = {6: "Cisco 7910", 7: "Cisco 7960", 8: "Cisco 7940", 9: "Cisco 7935", 115: "Cisco 7941",
              119: "Cisco 7971", 307: "Cisco 7911", 30006: "Cisco 7970", 30018: "Cisco 7961"}


class SccpProbe(threading.Thread):
    """Ascolta sulla porta 2000: un telefono con firmware SCCP prova a registrarsi qui.
    Non risponde: legge solo il nome e il modello del telefono e li scrive nel log."""

    def __init__(self, port):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("0.0.0.0", port))
        self.sock.listen(5)
        self.seen = set()

    def stop(self):
        self.running = False
        try:
            self.join(2)
        except RuntimeError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    def run(self):
        self.running = True
        self.sock.settimeout(1)
        while self.running:
            try:
                c, addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            threading.Thread(target=self.handle, args=(c, addr), daemon=True).start()

    def handle(self, c, addr):
        try:
            c.settimeout(5)
            if addr[0] not in self.seen:
                self.seen.add(addr[0])
                log.warning("SCCP %s: il telefono si e' collegato alla porta 2000", addr[0])
            data = c.recv(512)
            if len(data) >= 44 and struct.unpack("<I", data[8:12])[0] == 1:
                name = data[12:28].split(b"\0")[0].decode("ascii", "replace")
                dtype = struct.unpack("<I", data[40:44])[0]
                if (name, dtype) not in self.seen:
                    self.seen.add((name, dtype))
                    log.warning("SCCP %s: %s prova a registrarsi con SCCP. MODELLO = %s (codice %d). "
                                "Serve il firmware SIP di questo modello.", addr[0], name,
                                SCCP_TYPES.get(dtype, "sconosciuto"), dtype)
        except Exception:  # noqa
            pass
        finally:
            c.close()


# --------------------------------------------------------------------------- SIP
CANON = {"cseq": "CSeq", "call-id": "Call-ID", "www-authenticate": "WWW-Authenticate",
         "max-forwards": "Max-Forwards", "content-length": "Content-Length",
         "content-type": "Content-Type", "user-agent": "User-Agent", "record-route": "Record-Route"}
COMPACT = {"v": "via", "f": "from", "t": "to", "i": "call-id", "m": "contact", "l": "content-length",
           "c": "content-type", "k": "supported", "e": "content-encoding"}
URI_RE = re.compile(r"sips?:(?:([^@;>\s]+)@)?([^:;>\s?]+)(?::(\d+))?")
IP_RE = re.compile(r"^\d+\.\d+\.\d+\.\d+$")


def parse_uri(s):
    m = URI_RE.search(s or "")
    if not m:
        return "", "", None
    return m.group(1) or "", m.group(2), int(m.group(3)) if m.group(3) else None


class Msg:
    def __init__(self, raw):
        head, _, self.body = raw.partition(b"\r\n\r\n")
        lines = head.decode("utf-8", "replace").split("\r\n")
        self.start = lines[0].strip()
        self.h = []  # (nome originale, nome normalizzato, valore)
        for l in lines[1:]:
            if not l:
                continue
            if l[0] in " \t" and self.h:
                o, n, v = self.h[-1]
                self.h[-1] = (o, n, v + " " + l.strip())
                continue
            if ":" not in l:
                continue
            o, v = l.split(":", 1)
            o = o.strip()
            n = COMPACT.get(o.lower(), o.lower())
            if n in ("via", "route"):  # una riga per ogni Via / Route
                for piece in v.split(","):
                    self.h.append((o, n, piece.strip()))
            else:
                self.h.append((o, n, v.strip()))
        self.is_req = not self.start.startswith("SIP/2.0")
        parts = self.start.split(" ", 2)
        if self.is_req:
            self.method, self.uri = parts[0].upper(), parts[1]
        else:
            self.status = int(parts[1])

    def get(self, n, default=None):
        for o, k, v in self.h:
            if k == n:
                return v
        return default

    def getall(self, n):
        return [v for o, k, v in self.h if k == n]

    def dump(self):
        out = [self.start] + [f"{o}: {v}" for o, k, v in self.h]
        return ("\r\n".join(out) + "\r\n\r\n").encode() + self.body


def reply_tag(req):
    return hashlib.md5((req.get("call-id", "") + req.get("from", "")).encode()).hexdigest()[:8]


def make_reply(req, code, reason, extra=(), body=""):
    to = req.get("to", "")
    if code != 100 and "tag=" not in to:
        to += ";tag=" + reply_tag(req)
    L = [f"SIP/2.0 {code} {reason}"]
    L += [f"Via: {v}" for v in req.getall("via")]
    L += [f"From: {req.get('from', '')}", f"To: {to}", f"Call-ID: {req.get('call-id', '')}",
          f"CSeq: {req.get('cseq', '')}", "Server: cisco_voip"]
    L += list(extra)
    L.append(f"Content-Length: {len(body.encode())}")
    return ("\r\n".join(L) + "\r\n\r\n").encode() + body.encode()


def local_ip_for(peer):
    """IP di questo PC usato per raggiungere 'peer' (LAN o Tailscale)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((peer, 9))
        return s.getsockname()[0]
    except OSError:
        return SERVER_IP
    finally:
        s.close()


def detect_tailscale_ip():
    ip = local_ip_for("100.100.100.100")
    return ip if ip.startswith("100.") else None


def is_tailnet(ip):
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return False


class RelayCall:
    """Una chiamata con audio rilanciato: un socket RTP per ciascuna delle due parti."""

    def __init__(self, ips):
        self.socks, self.port, self.ep = {}, {}, {}
        for ip in ips:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            for _ in range(300):
                try:
                    s.bind(("0.0.0.0", random.randrange(30000, 31000, 2)))
                    break
                except OSError:
                    continue
            else:
                s.bind(("0.0.0.0", 0))
            self.socks[ip] = s
            self.port[ip] = s.getsockname()[1]
        self.last = time.time()
        self.pt = None            # codec G.711 negoziato (0 = PCMU, 8 = PCMA)
        self.hold_by = None       # IP di chi ha messo in attesa
        self.moh = None           # RtpStream con la musica verso chi e' in attesa
        self.next_t = 0.0

    def close(self):
        for s in self.socks.values():
            try:
                s.close()
            except OSError:
                pass


class MediaRelay(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.calls = {}
        self.lock = threading.Lock()
        self.running = True
        self.version = 0
        self.held = set()
        self.wake_r, self.wake_w = socket.socketpair()   # sveglia il ciclo quando cambia l'elenco delle chiamate
        self.wake_r.setblocking(False)

    def poke(self):
        self.version += 1
        try:
            self.wake_w.send(b"x")
        except OSError:
            pass

    def has(self, cid):
        return cid in self.calls

    def ensure(self, cid, a_ip, b_ip):
        with self.lock:
            c = self.calls.get(cid)
            created = c is None
            if created:
                c = self.calls[cid] = RelayCall([a_ip, b_ip])
        if created:
            self.poke()
            log.info("RELAY audio attivo: %s <-> %s (porte %s)", a_ip, b_ip,
                     "/".join(str(v) for v in c.port.values()))
        return c

    def set_hold(self, cid, holder_ip, on):
        c = self.calls.get(cid)
        if not c:
            return
        if on:
            if c.hold_by == holder_ip:
                return
            if c.pt not in (0, 8):
                log.warning("ATTESA: codec della chiamata non G.711, niente musica")
                return
            tr = pick_track()
            c.moh = RtpStream(get_moh(c.pt, tr), c.pt, loop=True)
            c.next_t = 0.0
            c.hold_by = holder_ip
            self.held.add(cid)
            other = next((i for i in c.socks if i != holder_ip), None)
            log.info("ATTESA: %s ha messo in attesa la chiamata, parte la musica \"%s\" (codec %s, verso %s)", holder_ip,
                     tr.name if tr else "predefinita", "PCMU" if c.pt == 0 else "PCMA", c.ep.get(other))
        else:
            if c.hold_by is None or c.hold_by != holder_ip:
                return
            c.hold_by, c.moh = None, None
            self.held.discard(cid)
            log.info("ATTESA terminata: la conversazione riprende")
        self.poke()

    def end(self, cid):
        self.held.discard(cid)
        with self.lock:
            c = self.calls.pop(cid, None)
        if c:
            c.close()
            self.poke()
            log.info("RELAY audio chiuso")

    def stop(self):
        self.running = False
        self.poke()
        try:
            self.join(2)
        except RuntimeError:
            pass
        for cid in list(self.calls):
            self.end(cid)

    def run(self):
        table, ver, last_gc = {}, -1, time.time()
        while self.running:
            if ver != self.version:
                with self.lock:
                    table = {s: (c, ip) for c in self.calls.values() for ip, s in c.socks.items()}
                    ver = self.version
            try:
                ready, _, _ = select.select(list(table) + [self.wake_r], [], [], 0.02 if self.held else 1.0)
            except (OSError, ValueError):
                ver = -1          # un socket e' stato chiuso: ricostruisci l'elenco
                time.sleep(0.005)
                continue
            for s in ready:
                if s is self.wake_r:
                    try:
                        self.wake_r.recv(4096)
                    except OSError:
                        pass
                    continue
                try:
                    data, a = s.recvfrom(4096)
                except OSError:
                    continue
                c, ip = table[s]
                c.last = time.time()
                if c.ep.get(ip) is None or c.ep[ip][0] == a[0]:
                    c.ep[ip] = a                      # latching: ricorda da dove arriva davvero
                if c.hold_by is not None and ip == c.hold_by:
                    continue                          # chi ha messo in attesa non deve coprire la musica
                other = next((i for i in c.socks if i != ip), None)
                dst = c.ep.get(other)
                if dst:
                    try:
                        c.socks[other].sendto(data, dst)
                    except OSError:
                        pass
            if self.held:
                mono = time.monotonic()
                for cid in list(self.held):
                    c = self.calls.get(cid)
                    if not c or not c.moh:
                        continue
                    held_ip = next((i for i in c.socks if i != c.hold_by), None)
                    dst = c.ep.get(held_ip)
                    if not dst:
                        if not getattr(c, "warned", False):
                            c.warned = True
                            log.warning("ATTESA: non conosco l'indirizzo audio di %s, la musica non puo' partire", held_ip)
                        continue
                    if not getattr(c, "sent_log", False):
                        c.sent_log = True
                        log.info("ATTESA: invio la musica a %s:%s", dst[0], dst[1])
                    if c.next_t == 0.0 or mono - c.next_t > 0.2:
                        c.next_t = mono
                    while c.next_t <= mono:
                        pkt = c.moh.next_packet()
                        try:
                            c.socks[held_ip].sendto(pkt, dst)
                            c.nsent = getattr(c, "nsent", 0) + 1
                            if c.nsent == 250:
                                log.info("ATTESA: inviati 250 pacchetti di musica a %s:%s (5 secondi)", dst[0], dst[1])
                        except (OSError, TypeError):
                            pass
                        c.next_t += 0.02
                    c.last = time.time()
            now = time.time()
            if now - last_gc > 5:
                last_gc = now
                for cid in [k for k, c in list(self.calls.items()) if now - c.last > 300]:
                    self.end(cid)


class SipServer(threading.Thread):
    def __init__(self, port):
        super().__init__(daemon=True)
        self.port = port
        self.reg = {}  # interno -> {"addr": (ip, porta), "exp": timestamp}
        self.relay = MediaRelay()
        self.services = {}
        self.rb_pending = {}
        self.outcalls = {}
        self.alarm_threads = []
        self.inv_info = {}
        self.vm_pending = {}      # chiamate verso un interno che potrebbero finire in segreteria
        self.vm_taken = {}        # chiamate gia' passate alla segreteria
        self.mwi_subs = {}        # interno -> dialogo della SUBSCRIBE message-summary
        self.dialogs = {}         # Call-ID -> {ip: contatto reale}: i messaggi in-dialog passano sempre da qui
        self.trunk = TrunkClient(self)   # linea esterna (account SIP del provider)
        global ACTIVE_SIP
        ACTIVE_SIP = self
        if CFG.get("moh_enabled", True):
            threading.Thread(target=lambda: [get_moh(pt, tr) for tr in moh_tracks() for pt in (0, 8)], daemon=True).start()
        self.my_ips = {SERVER_IP, "127.0.0.1"}
        try:
            self.my_ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
        self.ts_ip = detect_tailscale_ip()
        if self.ts_ip:
            self.my_ips.add(self.ts_ip)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("0.0.0.0", port))

    def send(self, data, addr):
        try:
            self.sock.sendto(data, addr)
        except OSError as e:
            log.error("SIP invio a %s fallito: %s", addr, e)

    def run(self):
        self.running = True
        self.relay.start()
        self.trunk.start()
        self.sock.settimeout(1)
        while self.running:
            try:
                self.vm_tick()
            except Exception as e:  # noqa
                log.error("SEGRETERIA: %s", e)
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data.strip():
                continue  # keepalive
            try:
                m = Msg(data)
                if m.is_req:
                    self.on_request(m, addr)
                else:
                    self.on_response(m, addr)
            except Exception as e:  # noqa
                log.error("SIP messaggio non gestito da %s: %s", addr, e)

    def stop(self):
        self.running = False
        try:
            self.trunk.stop()
        except Exception:  # noqa
            pass
        for svc in list(self.services.values()):
            svc.stop_event.set()
        for th in self.alarm_threads:
            th.stop_event.set()
        try:
            self.join(2)
        except RuntimeError:
            pass
        self.relay.stop()
        try:
            self.sock.close()
        except OSError:
            pass

    def is_me(self, host, port):
        if port is not None and port != self.port:
            return False
        if host in self.my_ips:
            return True
        if IP_RE.match(host or "") and local_ip_for(host) == host:   # un IP di questo PC non ancora noto
            self.my_ips.add(host)
            return True
        return False

    def is_mine_uri(self, v):
        _, host, port = parse_uri(v)
        return self.is_me(host, port)

    def is_mine_via(self, v):
        mm = re.match(r"SIP/2\.0/\w+\s+([^;:\s]+)(?::(\d+))?", v)
        return bool(mm) and self.is_me(mm.group(1), int(mm.group(2)) if mm.group(2) else None)

    def on_service(self, m, addr, kind="directory"):
        cid = m.get("call-id", "")
        s0 = self.services.get(cid)
        if s0 is not None and hasattr(s0, "phone_msg"):          # chiamata verso l'esterno gestita dal server
            return s0.phone_msg(m, addr)
        if m.method == "INVITE":
            if cid in self.services:
                return                              # ritrasmissione
            svc = self.services[cid] = (PageCall if kind == "pageall" else ServiceCall)(self, m, addr, kind)
            self.send(make_reply(m, 100, "Trying"), addr)
            log.info("SIP  chiamata %s -> %s (linea informativa: %s)", parse_uri(m.get("from"))[0],
                     parse_uri(m.uri)[0], SERVICE_LABEL.get(kind, kind))
            svc.start()
        elif m.method == "ACK":
            return
        elif m.method == "BYE":
            self.send(make_reply(m, 200, "OK"), addr)
            svc = self.services.pop(cid, None)
            if svc:
                svc.stop_event.set()
        elif m.method == "CANCEL":
            self.send(make_reply(m, 200, "OK"), addr)
            svc = self.services.get(cid)
            if svc and not svc.answered:
                svc.cancelled = True
                svc.stop_event.set()
        elif m.method == "OPTIONS":
            self.send(make_reply(m, 200, "OK", ["Allow: INVITE, ACK, CANCEL, BYE, OPTIONS"]), addr)
        else:
            self.send(make_reply(m, 405, "Method Not Allowed"), addr)

    def on_trunk_inbound(self, m, addr, t):
        """Chiamata in arrivo dal provider: squilla il primo interno registrato dell'elenco (o risponde la segreteria)."""
        targets = [x.strip() for x in str(t.get("inbound", "")).split(",") if x.strip()]
        frm = parse_uri(m.get("from"))[0] or "sconosciuto"
        ext = next((e for e in targets if self.lookup(e)), None)
        if ext is None:
            if targets and CFG.get("voicemail_enabled", True):
                log.info("LINEA ESTERNA: chiamata in arrivo da %s: nessun interno registrato, risponde la segreteria", frm)
                return self.on_voicemail(m, addr, targets[0])
            log.warning("LINEA ESTERNA: chiamata in arrivo da %s ma nessun interno raggiungibile", frm)
            return self.send(make_reply(m, 480, "Temporarily Unavailable"), addr)
        tgt = self.lookup(ext)
        uri = f"sip:{ext}@{tgt[0]}:{tgt[1]}"
        m.start, m.uri = f"INVITE {uri} SIP/2.0", uri
        log.info("LINEA ESTERNA: chiamata in arrivo da %s -> interno %s", frm, ext)
        self.forward(m, addr, tgt)

    def peer_for(self, user, addr):
        for pr in CFG.get("peers", []):
            pre = str(pr.get("prefix", ""))
            if pre and user.startswith(pre) and addr[0] != pr.get("host"):
                return (pr["host"], int(pr.get("port", 5060)))
        return None

    def lookup(self, user):
        r = self.reg.get(user)
        if r and r["exp"] > time.time():
            return r["addr"]
        return None

    # -- REGISTER
    def on_register(self, m, addr):
        user, _, _ = parse_uri(m.get("to"))
        contact = m.get("contact", "")
        exp = m.get("expires")
        mm = re.search(r"expires=(\d+)", contact, re.I)
        if mm:
            exp = mm.group(1)
        exp = int(exp) if exp not in (None, "") else 3600
        cuser, chost, cport = parse_uri(contact)
        dest = (chost, cport or 5060) if chost == addr[0] else addr
        if contact.strip() == "*" or exp == 0:
            if self.reg.pop(user, None):
                log.info("SIP  %-4s deregistrato (%s)", user, addr[0])
            return self.send(make_reply(m, 200, "OK"), addr)
        old = self.reg.get(user)
        self.reg[user] = {"addr": dest, "exp": time.time() + exp + 10}
        if not old or old["addr"] != dest:
            log.info("SIP  %-4s REGISTRATO da %s:%s (scade tra %ds)", user, dest[0], dest[1], exp)
        clean = re.sub(r";\s*expires=\d+", "", contact, flags=re.I)
        extra = [f"Contact: {clean};expires={exp}", f"Expires: {exp}",
                 "Date: " + time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())]
        self.send(make_reply(m, 200, "OK", extra), addr)
        if (not old or old["addr"] != dest) and vm_count(user):
            threading.Timer(1.5, self.mwi_notify, args=(user,)).start()

    # -- richieste
    def on_request(self, m, addr):
        oc = self.outcalls.get(m.get("call-id", ""))
        if oc:                        # messaggio dentro una chiamata generata dal server (sveglia)
            oc.q.put((m, addr))
            return
        if m.method == "REGISTER":
            return self.on_register(m, addr)
        svc = self.services.get(m.get("call-id", ""))
        if svc and m.method in ("BYE", "CANCEL", "ACK", "OPTIONS", "INVITE", "INFO", "UPDATE"):
            return self.on_service(m, addr, svc.kind)             # messaggi dentro una chiamata gestita dal server
        user, host, port = parse_uri(m.uri)
        kind = service_kind(user)
        if kind and user not in self.reg and (not host or self.is_me(host, port)):
            return self.on_service(m, addr, kind)
        t = trunk_cfg()
        if t["ready"]:
            if self.trunk.is_trunk_addr(addr[0]):                  # dal provider
                if m.method == "OPTIONS":
                    return self.send(make_reply(m, 200, "OK", ["Allow: INVITE, ACK, CANCEL, BYE, OPTIONS"]), addr)
                if m.method == "INVITE" and "tag=" not in m.get("to", ""):
                    return self.on_trunk_inbound(m, addr, t)
                if m.method in ("NOTIFY", "MESSAGE", "INFO") and "tag=" not in m.get("to", ""):
                    return self.send(make_reply(m, 200, "OK"), addr)
            elif (m.method == "INVITE" and "tag=" not in m.get("to", "") and user.startswith(t["prefix"])
                  and len(user) > len(t["prefix"]) and user not in self.reg and user not in vm_exts()):
                if m.get("call-id", "") not in self.services:     # un telefono compone 9 + numero: esco dal provider
                    num = re.sub(r"[^0-9+*#]", "", user[len(t["prefix"]):])
                    svc = self.services[m.get("call-id", "")] = TrunkOutCall(self, m, addr, num)
                    svc.start()
                return
        pf = str(CFG.get("intercom_prefix", "7"))
        if (CFG.get("intercom_enabled", True) and m.method == "INVITE" and "tag=" not in m.get("to", "") and pf
                and user.startswith(pf) and len(user) > len(pf) and user not in self.reg
                and (not host or self.is_me(host, port)) and self.lookup(user[len(pf):])):
            ext = user[len(pf):]                                   # interfono: la chiamata chiede la risposta automatica
            caller = parse_uri(m.get("from"))[0] or "?"
            newuri = f"sip:{ext}@{host}" + (f":{port}" if port and port != 5060 else "") if host else f"sip:{ext}"
            m.start, m.uri, user = f"INVITE {newuri} SIP/2.0", newuri, ext
            srvip = local_ip_for(addr[0])
            m.h.append(("Alert-Info", "alert-info", f"<sip:{srvip}>;info=alert-autoanswer"))
            m.h.append(("Call-Info", "call-info", f"<sip:{srvip}>;answer-after=0"))
            log.info("INTERFONO: %s -> %s (risposta automatica in vivavoce)", caller, ext)
        if m.method == "OPTIONS" and (not user or (user not in self.reg and self.is_me(host, port))):
            return self.send(make_reply(m, 200, "OK", ["Allow: INVITE, ACK, CANCEL, BYE, OPTIONS, REGISTER"]), addr)
        if m.method == "SUBSCRIBE" and "message-summary" in m.get("event", "").lower():
            return self.on_mwi_subscribe(m, addr)
        if m.method in ("SUBSCRIBE", "PUBLISH"):
            return self.send(make_reply(m, 200, "OK", [f"Expires: {m.get('expires', '0')}"]), addr)
        peer = False
        dlg = self.dialogs.get(m.get("call-id", ""))
        other = [v for ip, v in (dlg or {}).items() if ip != addr[0]] if dlg and addr[0] in dlg else []
        if other and "tag=" in m.get("to", "") and m.method != "REGISTER":
            curi, ch, cp = other[0]
            m.start = f"{m.method} {curi} SIP/2.0"
            m.uri = curi
            host, port, user = ch, cp, parse_uri(curi)[0]
            if m.method == "ACK":
                self.forward(m, addr, (ch, cp))
                return
            if m.method in ("BYE", "CANCEL"):
                self.dialogs.pop(m.get("call-id", ""), None)
            return self.forward(m, addr, (ch, cp))
        if IP_RE.match(host or "") and not self.is_me(host, port):
            tgt = (host, port or 5060)
        else:
            tgt = self.lookup(user)
            if not tgt:
                tgt = self.peer_for(user, addr)
                peer = bool(tgt)
        # routing "loose": se restano Route non nostre, la richiesta va al prossimo server indicato
        others = [r for r in m.getall("route") if not self.is_mine_uri(r)]
        if others:
            _, rh, rp = parse_uri(others[0])
            if rh:
                tgt, peer = (rh, rp or 5060), False
        if m.method == "ACK":
            if tgt:
                self.forward(m, addr, tgt, peer)
            return
        if not tgt:
            if m.method == "INVITE" and "tag=" not in m.get("to", "") and user in vm_exts():
                log.info("SEGRETERIA: l'interno %s non e' registrato, risponde la segreteria", user)
                return self.on_voicemail(m, addr, user)
            if m.method == "INVITE":
                log.info("SIP  chiamata %s -> %s: interno non registrato (404)", parse_uri(m.get("from"))[0], user)
            return self.send(make_reply(m, 404, "Not Found"), addr)
        if peer:
            log.info("SIP  %s non e' di questa casa: inoltro al server collegato %s", user, tgt[0])
        if m.method == "INVITE":
            self.send(make_reply(m, 100, "Trying"), addr)
            log.info("SIP  chiamata %s -> %s", parse_uri(m.get("from"))[0], user)
        self.forward(m, addr, tgt, peer)

    def forward(self, m, addr, tgt, peer=False):
        mf = m.get("max-forwards")
        try:
            if mf is not None and int(mf) <= 1:
                return self.send(make_reply(m, 483, "Too Many Hops"), addr)
        except ValueError:
            pass
        cid = m.get("call-id", "")
        vm_user, orig = None, None
        if m.is_req and m.method == "CANCEL":
            self.vm_pending.pop(cid, None)                 # chi chiama ha riattaccato
        if (m.is_req and m.method == "INVITE" and "tag=" not in m.get("to", "") and not peer
                and CFG.get("voicemail_enabled", True) and not self.services.get(cid)):
            u = parse_uri(m.uri)[0]
            if u in vm_exts() and self.lookup(u) == tgt:
                vm_user, orig = u, Msg(m.dump())
        mode = CFG.get("relay_mode", "auto")
        relay = (m.method == "INVITE" and "tag=" not in m.get("to", "") and mode != "off" and addr[0] != tgt[0]
                 and (mode == "always" or CFG.get("moh_enabled", True)
                                       or is_tailnet(addr[0]) != is_tailnet(tgt[0])))
        local = local_ip_for(tgt[0])
        self.my_ips.add(local)
        # la richiesta e' indirizzata al server (magari al suo IP Tailscale): per il telefono la riscrivo
        # con l'indirizzo che il telefono conosce come proprio proxy, come fanno i proxy SIP normali
        if m.is_req:
            ruser, rhost, rport = parse_uri(m.uri)
            nh, nport = (tgt[0], tgt[1]) if peer else (local, self.port)
            if ruser and self.is_me(rhost, rport) and (rhost, rport or 5060) != (nh, nport):
                newuri = f"sip:{ruser}@{nh}" + ("" if nport == 5060 else f":{nport}")
                m.start = f"{m.method} {newuri} SIP/2.0"
                m.uri = newuri
            pf = str(CFG.get("intercom_prefix", "7"))
            if (m.method == "INVITE" and "tag=" not in m.get("to", "") and not peer and pf and ruser.startswith(pf)
                    and len(ruser) > len(pf) and ruser[len(pf):] in self.reg and ruser in self.reg):
                # linea 2 (interfono) del telefono: la riconosce solo se la chiamata e' indirizzata al suo IP (altrimenti 404)
                hp = f"{tgt[0]}:{tgt[1]}"
                newuri = f"sip:{ruser}@{hp}"
                m.start, m.uri = f"INVITE {newuri} SIP/2.0", newuri
                for i, (o, k, v) in enumerate(m.h):
                    if k == "to":
                        m.h[i] = (o, k, re.sub(r"sip:" + re.escape(ruser) + r"@[^>;\s]+", f"sip:{ruser}@{hp}", v, count=1))
                        break
            if m.method == "INVITE" and "tag=" not in m.get("to", ""):
                if len(self.inv_info) > 200:
                    self.inv_info.clear()
                self.inv_info[cid] = f"inviato a {tgt[0]}: {m.uri} | To: {m.get('to', '')} | From: {m.get('from', '')}"
        # marca la Via del chiamante con received/rport cosi' la risposta torna giusta
        for i, (o, k, v) in enumerate(m.h):
            if k == "via":
                hostm = re.match(r"SIP/2\.0/\w+\s+([^;:\s]+)", v)
                if hostm and hostm.group(1) != addr[0] and "received=" not in v:
                    v += f";received={addr[0]}"
                if re.search(r";rport(?!=)", v):
                    v = re.sub(r";rport(?!=)", f";rport={addr[1]}", v)
                m.h[i] = (o, k, v)
                break
        new, dropped = [], 0
        for o, k, v in m.h:
            if k == "route" and dropped < 2 and self.is_mine_uri(v):
                dropped += 1
                continue
            if k == "max-forwards" and v.strip().isdigit():
                v = str(int(v) - 1)
            new.append((o, k, v))
        m.h = new
        top = next((v for o, k, v in m.h if k == "via"), "")
        bm = re.search(r"branch=([^;,\s]+)", top)
        cs = (m.get("cseq", "0").split() or ["0"])[0]
        branch = "z9hG4bK" + hashlib.md5(((bm.group(1) if bm else "") + cid + cs).encode()).hexdigest()[:16]
        m.h.insert(0, ("Via", "via", f"SIP/2.0/UDP {local}:{self.port};branch={branch}"))
        if vm_user:
            if len(self.vm_pending) > 100:
                self.vm_pending.clear()
            self.vm_pending[cid] = {"orig": orig, "caller": addr, "tgt": tgt, "ext": vm_user, "branch": branch,
                                    "local": local, "uri": m.uri, "t0": time.time(), "ptag": None}
        if relay:
            lin = local_ip_for(addr[0])
            self.my_ips.add(lin)
            # doppio Record-Route: i messaggi successivi passano da qui verso entrambe le reti
            m.h.insert(0, ("Record-Route", "record-route", f"<sip:{lin}:{self.port};lr>"))
            m.h.insert(0, ("Record-Route", "record-route", f"<sip:{local}:{self.port};lr>"))
        if m.is_req and (m.method == "REFER" or (m.method == "INVITE" and "tag=" in m.get("to", ""))):
            sd = ""
            if m.body and "sdp" in m.get("content-type", "").lower():
                ls = [x.strip() for x in m.body.decode("utf-8", "replace").splitlines()]
                sd = " | SDP: " + " ".join(x for x in ls if x.startswith(("c=", "a=sendonly", "a=recvonly", "a=inactive", "a=sendrecv")))
            elif m.method == "INVITE":
                sd = " | senza SDP"
            log.info("DIALOGO %s da %s verso %s (relay %s)%s%s", m.method, addr[0], tgt[0],
                     "attivo" if self.relay.has(cid) else "NON attivo", sd,
                     f" | Refer-To: {m.get('refer-to', '')}" if m.method == "REFER" else "")
        if relay or self.relay.has(cid):
            if m.is_req and m.method == "INVITE" and "tag=" not in m.get("to", ""):
                self.take_contact(m, addr[0], tgt[0])
            self.rewrite_sdp(m, addr[0], tgt[0])
        self.send(m.dump(), tgt)
        if m.method in ("BYE", "CANCEL"):
            self.relay.end(cid)

    def take_contact(self, m, ip, dst_ip):
        """Memorizza il Contact reale di 'ip' e mette al suo posto quello del server (verso 'dst_ip'),
        cosi' attesa, trasferimento e BYE passano dal server anche se il telefono ignora Record-Route."""
        cid = m.get("call-id", "")
        for i, (o, k, v) in enumerate(m.h):
            if k == "contact":
                u, h, pt = parse_uri(v)
                if not h or h == "*":
                    return
                if len(self.dialogs) > 300:
                    self.dialogs.clear()
                self.dialogs.setdefault(cid, {})[ip] = (re.search(r"<([^>]+)>", v).group(1) if "<" in v else v.split(";")[0].strip(), h, pt or 5060)
                me = local_ip_for(dst_ip)
                self.my_ips.add(me)
                m.h[i] = (o, k, f"<sip:{u + '@' if u else ''}{me}:{self.port}>")
                return

    def rewrite_sdp(self, m, src_ip, dst_ip):
        """Sostituisce indirizzo e porta audio nell'SDP con quelli del relay verso 'dst_ip'."""
        if not m.body or "sdp" not in m.get("content-type", "").lower():
            return
        call = self.relay.ensure(m.get("call-id", ""), src_ip, dst_ip)
        if src_ip not in call.socks or dst_ip not in call.socks:
            return
        mine = local_ip_for(dst_ip)
        self.my_ips.add(mine)
        lines = m.body.decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
        sess_ip = media_ip = port = None
        section = "s"
        for ln in lines:
            if ln.startswith("m="):
                section = "audio" if (ln.startswith("m=audio") and port is None) else "other"
                if section == "audio":
                    try:
                        port = int(ln.split()[1])
                    except (IndexError, ValueError):
                        pass
            elif ln.startswith("c=IN IP4 "):
                ip = ln.split()[2]
                if section == "s":
                    sess_ip = ip
                elif section == "audio":
                    media_ip = ip
        ip = media_ip or sess_ip
        if ip and port and ip != "0.0.0.0":
            call.ep[src_ip] = (ip, port)
        # codec: nomi dichiarati dal client e filtro G.711 per i telefoni
        pts, names, sec = [], {}, "s"
        for ln in lines:
            if ln.startswith("m="):
                sec = "audio" if (ln.startswith("m=audio") and not pts) else "other"
                if sec == "audio":
                    pts = ln.split(" ")[3:]
                    if "SAVP" in ln:
                        log.warning("SDP: il client %s offre audio cifrato (SRTP): i Cisco 7940 non lo supportano. "
                                    "Nel client disattiva SRTP/cifratura media.", src_ip)
            elif sec == "audio" and ln.startswith("a=rtpmap:"):
                pt, _, nm = ln[9:].partition(" ")
                names[pt] = nm.split("/")[0]
        g711 = [x for x in pts if x in ("0", "8")]
        if g711 and not m.is_req and "INVITE" in m.get("cseq", "").upper():
            call.pt = int(g711[0])                       # la risposta indica il codec scelto
        elif g711 and call.pt is None:
            call.pt = int(g711[0])
        if m.is_req and m.method == "INVITE" and "tag=" in m.get("to", "") and CFG.get("moh_enabled", True):
            holding = any(ln.strip() in ("a=sendonly", "a=inactive") for ln in lines) or \
                any(ln.strip().startswith("c=IN IP4 0.0.0.0") for ln in lines)
            self.relay.set_hold(m.get("call-id", ""), src_ip, holding)
        if m.is_req and m.method == "INVITE" and "tag=" not in m.get("to", "") and pts:
            log.info("SDP  %s offre codec: %s", src_ip, ", ".join(names.get(x, {"0": "PCMU", "8": "PCMA", "18": "G729"}.get(x, x)) for x in pts))
        keep = None
        if CFG.get("relay_g711_only", True) and pts:
            ok = ("0", "8") if CFG.get("moh_enabled", True) else ("0", "8", "18")
            keep = [x for x in pts if x in ok or names.get(x, "").lower() == "telephone-event"]
            if not any(x in ("0", "8") for x in keep):
                log.warning("SDP: il client %s non offre G.711 (PCMU/PCMA): il telefono Cisco non potra' rispondere. "
                            "Nel client attiva PCMU/PCMA.", src_ip)
                keep = None
        out, audio_done, in_audio = [], False, False
        for ln in lines:
            if ln.startswith("m="):
                parts = ln.split(" ")
                in_audio = ln.startswith("m=audio") and not audio_done
                if in_audio and len(parts) > 1:
                    parts[1] = str(call.port[dst_ip])
                    if keep:
                        parts = parts[:3] + keep
                    audio_done = True
                elif ln.startswith("m=video") and len(parts) > 1:
                    parts[1] = "0"
                ln = " ".join(parts)
            elif ln.startswith("c=IN IP4 ") and not ln.endswith(" 0.0.0.0"):
                ln = f"c=IN IP4 {mine}"
            elif ln.strip() == "a=inactive" and m.is_req and "tag=" in m.get("to", "") and CFG.get("moh_enabled", True):
                ln = "a=sendonly"           # un telefono che riceve 'inactive' non riproduce l'audio: cosi' sente la musica
                call.inactive_hold = True
            elif ln.strip() == "a=recvonly" and not m.is_req and getattr(call, "inactive_hold", False) \
                    and "INVITE" in m.get("cseq", "").upper():
                ln = "a=inactive"           # a chi ha messo in attesa rispondo come si aspetta
                call.inactive_hold = False
            elif ln.startswith(("a=rtcp:", "a=candidate", "a=ice-", "a=rtcp-mux", "a=crypto")):
                continue
            elif in_audio and keep and ln.startswith(("a=rtpmap:", "a=fmtp:")) and \
                    ln.split(":", 1)[1].split(" ")[0] not in keep:
                continue
            out.append(ln)
        m.body = ("\r\n".join(out).rstrip("\r\n") + "\r\n").encode()
        for i, (o, k, v) in enumerate(m.h):
            if k == "content-length":
                m.h[i] = (o, k, str(len(m.body)))

    RB_VARIANTS = (("check-sync", None), ("check-sync", "active"), ("reboot_now", None), ("check-sync;reboot=true", None))

    def _notify_reboot(self, ext, ip, port, idx):
        ev, sub = self.RB_VARIANTS[idx]
        me = local_ip_for(ip)
        self.my_ips.add(me)
        br = "z9hG4bKrb" + secrets.token_hex(5)
        self.rb_pending[br] = (ext, ip, port, idx)
        L = [f"NOTIFY sip:{ext}@{ip}:{port} SIP/2.0",
             f"Via: SIP/2.0/UDP {me}:{self.port};branch={br}",
             f"From: <sip:cisco_voip@{me}>;tag={secrets.token_hex(4)}",
             f"To: <sip:{ext}@{ip}>",
             f"Call-ID: {secrets.token_hex(8)}@{me}", "CSeq: 1 NOTIFY", f"Contact: <sip:cisco_voip@{me}:{self.port}>",
             f"Event: {ev}"]
        if sub:
            L.append(f"Subscription-State: {sub}")
        L += ["Max-Forwards: 70", "Content-Length: 0", "", ""]
        self.send("\r\n".join(L).encode(), (ip, port))
        log.info("RIAVVIO: richiesta (variante %d: Event: %s%s) inviata al telefono %s (%s:%s)", idx + 1, ev,
                 f", Subscription-State: {sub}" if sub else "", ext, ip, port)

    def reboot_phones(self, exts=None):
        """Manda ai telefoni registrati un NOTIFY 'check-sync': il Cisco riscarica la configurazione e si riavvia.
        Se il telefono rifiuta (4xx) provo le varianti successive e ricordo quella che funziona."""
        sent = []
        sync_value(bump=True)      # valore nuovo: il telefono lo vede diverso in syncinfo.xml e si riavvia
        first = int(CFG.get("reboot_variant", 0))
        for ext, r in list(self.reg.items()):
            if exts and ext not in exts:
                continue
            self._notify_reboot(ext, r["addr"][0], r["addr"][1], first if first < len(self.RB_VARIANTS) else 0)
            sent.append(ext)
        if not sent:
            log.warning("RIAVVIO: nessun telefono registrato da riavviare")
        else:
            t0 = time.time()
            log.info("RIAVVIO: il telefono aspetta 20 secondi di riposo (non toccarlo, niente chiamate), poi legge syncinfo.xml")
            threading.Timer(90.0, self._rb_report, args=(t0, list(sent), CFG.get("sync_value"))).start()
        return sent

    def _rb_report(self, t0, exts, sync):
        """Dopo 90 secondi dice che cosa e' successo: il telefono ha letto syncinfo.xml? e' ripartito?"""
        got = SYNC_FETCH.get("t", 0) >= t0
        gone = SYNC_FETCH.get("boot", 0) >= t0          # ha riscaricato la configurazione = e' ripartito
        if got:
            log.info("RIAVVIO: il telefono ha letto syncinfo.xml (SYNC=%s). %s", sync,
                     "E' ripartito (ha riscaricato la configurazione): funziona." if gone else
                     "Ma non e' ripartito: ritiene il valore uguale a quello che ha gia' (provo a cambiare formato).")
            if not gone:
                self._rb_next_format()
        else:
            log.warning("RIAVVIO: in 90 secondi il telefono NON ha chiesto syncinfo.xml. Controlla che sia a riposo "
                        "(cornetta giu', nessuna chiamata) e che la porta TFTP 69 sia libera e raggiungibile.")

    def _rb_next_format(self):
        """Il telefono legge syncinfo.xml ma non riparte: alla prossima richiesta uso un formato diverso."""
        with CFG_LOCK:
            CFG["sync_format"] = (int(CFG.get("sync_format", 0)) + 1) % 3
            save_cfg()
        log.info("RIAVVIO: al prossimo tentativo uso il formato %d di syncinfo.xml", CFG["sync_format"] + 1)

    # -- segreteria
    def vm_tick(self):
        if not self.vm_pending:
            return
        lim = max(5, int(CFG.get("voicemail_timeout", 25)))
        for cid, p in list(self.vm_pending.items()):
            if time.time() - p["t0"] > lim:
                log.info("SEGRETERIA: l'interno %s non risponde da %d secondi", p["ext"], lim)
                self.vm_take(cid, cancel=True)

    def vm_ack_cancel(self, p, kind, to=None):
        """CANCEL o ACK verso l'interno chiamato, con lo stesso ramo dell'INVITE inoltrato."""
        o = p["orig"]
        num = (o.get("cseq", "1").split() or ["1"])[0]
        L = [f"{kind} {p['uri']} SIP/2.0",
             f"Via: SIP/2.0/UDP {p['local']}:{self.port};branch={p['branch']}", "Max-Forwards: 70",
             f"From: {o.get('from', '')}", f"To: {to or o.get('to', '')}", f"Call-ID: {o.get('call-id', '')}",
             f"CSeq: {num} {kind}", "Content-Length: 0", "", ""]
        self.send("\r\n".join(L).encode(), p["tgt"])

    def vm_take(self, cid, cancel=False):
        p = self.vm_pending.pop(cid, None)
        if not p:
            return
        if len(self.vm_taken) > 100:
            self.vm_taken.clear()
        self.vm_taken[cid] = p
        if cancel:
            self.vm_ack_cancel(p, "CANCEL")
        self.relay.end(cid)
        self.dialogs.pop(cid, None)
        o = p["orig"]
        if p.get("ptag") and "tag=" not in o.get("to", ""):      # stesso tag del 180 che chi chiama ha gia' visto
            o.h = [(a, k, v + ";tag=" + p["ptag"]) if k == "to" else (a, k, v) for a, k, v in o.h]
        self.on_voicemail(o, p["caller"], p["ext"])

    def vm_response(self, m, addr, cid):
        """Risposte dell'interno chiamato: True se le ho gestite io (non vanno inoltrate a chi chiama)."""
        p = self.vm_pending.get(cid)
        if p is None:
            t = self.vm_taken.get(cid)
            if t is not None and m.status >= 200:
                if m.status >= 300:
                    self.vm_ack_cancel(t, "ACK", m.get("to", ""))      # chiudo la transazione con l'interno
                else:
                    log.warning("SEGRETERIA: l'interno %s ha risposto proprio mentre passava alla segreteria", t["ext"])
                return True
            return t is not None
        if m.status in (180, 183):
            mt = re.search(r"tag=([^;>\s]+)", m.get("to", ""))
            if mt:
                p["ptag"] = mt.group(1)
            return False
        if 200 <= m.status < 300:
            self.vm_pending.pop(cid, None)                      # ha risposto: nessuna segreteria
            return False
        if m.status >= 400 and m.status not in (401, 407):
            log.info("SEGRETERIA: l'interno %s risponde %s", p["ext"], m.start)
            self.vm_ack_cancel(p, "ACK", m.get("to", ""))
            self.vm_take(cid, cancel=False)
            return True
        return False

    def on_voicemail(self, m, addr, ext):
        cid = m.get("call-id", "")
        if cid in self.services:
            return
        svc = self.services[cid] = VoicemailCall(self, m, addr, ext)
        self.send(make_reply(m, 100, "Trying"), addr)
        log.info("SEGRETERIA: chiamata %s -> %s", parse_uri(m.get("from"))[0], ext)
        svc.start()

    def mwi_body(self, ext):
        n = vm_count(ext)
        me = local_ip_for((self.reg.get(ext) or {"addr": ("127.0.0.1", 0)})["addr"][0])
        return (f"Messages-Waiting: {'yes' if n else 'no'}\r\nMessage-Account: sip:{CFG.get('voicemail_ext', '90')}@{me}\r\n"
                f"Voice-Message: {n}/0 (0/0)\r\n")

    def mwi_notify(self, ext):
        """Accende o spegne la spia dei messaggi sul telefono."""
        r = self.reg.get(ext)
        if not r or not CFG.get("voicemail_enabled", True):
            return
        ip, port = r["addr"]
        me = local_ip_for(ip)
        self.my_ips.add(me)
        body = self.mwi_body(ext)
        sub = self.mwi_subs.get(ext)
        if sub:
            sub["cseq"] += 1
            L = [f"NOTIFY {sub['contact']} SIP/2.0", f"From: {sub['to']}", f"To: {sub['from']}",
                 f"Call-ID: {sub['cid']}", f"CSeq: {sub['cseq']} NOTIFY"]
        else:
            L = [f"NOTIFY sip:{ext}@{ip}:{port} SIP/2.0", f"From: <sip:{ext}@{me}>;tag={secrets.token_hex(4)}",
                 f"To: <sip:{ext}@{ip}>", f"Call-ID: {secrets.token_hex(8)}@{me}", "CSeq: 1 NOTIFY"]
        L = [L[0], f"Via: SIP/2.0/UDP {me}:{self.port};branch=z9hG4bKmw{secrets.token_hex(5)}"] + L[1:]
        L += [f"Contact: <sip:{ext}@{me}:{self.port}>", "Event: message-summary", "Subscription-State: active",
              "Content-Type: application/simple-message-summary", "Max-Forwards: 70",
              f"Content-Length: {len(body.encode())}", "", body]
        self.send("\r\n".join(L).encode(), (ip, port))
        log.info("SEGRETERIA: spia messaggi dell'interno %s: %d messaggi", ext, vm_count(ext))

    def on_mwi_subscribe(self, m, addr):
        ext = parse_uri(m.get("from"))[0]
        exp = m.get("expires", "3600")
        to = m.get("to", "")
        if "tag=" not in to:
            to += ";tag=" + reply_tag(m)
        mc = re.search(r"<([^>]+)>", m.get("contact", ""))
        self.mwi_subs[ext] = {"cid": m.get("call-id", ""), "from": m.get("from", ""), "to": to,
                              "cseq": 0, "contact": mc.group(1) if mc else f"sip:{ext}@{addr[0]}:{addr[1]}"}
        self.send(make_reply(m, 200, "OK", [f"Expires: {exp}", f"Contact: <sip:{ext}@{local_ip_for(addr[0])}:{self.port}>"]), addr)
        threading.Timer(0.3, self.mwi_notify, args=(ext,)).start()

    def on_response(self, m, addr):
        oc = self.outcalls.get(m.get("call-id", ""))
        if oc and "z9hG4bKrb" not in (m.get("via") or ""):
            oc.q.put((m, addr))
            return
        if "z9hG4bKrb" in (m.get("via") or "") and "NOTIFY" in m.get("cseq", "").upper():
            log.info("RIAVVIO: il telefono %s risponde: %s", addr[0], m.start)
            mb = re.search(r"branch=(z9hG4bKrb\w+)", m.get("via", ""))
            pend = self.rb_pending.pop(mb.group(1), None) if mb else None
            if pend and m.status >= 400 and pend[3] + 1 < len(self.RB_VARIANTS):
                self._notify_reboot(pend[0], pend[1], pend[2], pend[3] + 1)
            elif pend and 200 <= m.status < 300 and CFG.get("reboot_variant", 0) != pend[3]:
                with CFG_LOCK:
                    CFG["reboot_variant"] = pend[3]
                    save_cfg()
                log.info("RIAVVIO: variante %d accettata dal telefono, la ricordo", pend[3] + 1)
            elif pend and m.status >= 400:
                log.warning("RIAVVIO: il telefono %s rifiuta tutte le varianti", addr[0])
            return
        cid0 = m.get("call-id", "")
        if "INVITE" in m.get("cseq", "").upper() and (cid0 in self.vm_pending or cid0 in self.vm_taken):
            if self.vm_response(m, addr, cid0):
                return
        vias = [i for i, (o, k, v) in enumerate(m.h) if k == "via"]
        if len(vias) < 2 or not self.is_mine_via(m.h[vias[0]][2]):
            return
        nxt = m.h[vias[1]][2]
        del m.h[vias[0]]
        mm = re.match(r"SIP/2\.0/\w+\s+([^;:\s]+)(?::(\d+))?(.*)", nxt)
        if not mm:
            return
        host, port, params = mm.group(1), int(mm.group(2) or 5060), mm.group(3)
        rec = re.search(r"received=([^;]+)", params)
        rp = re.search(r"rport=(\d+)", params)
        dest = ((rec.group(1) if rec else host), int(rp.group(1)) if rp else port)
        cid = m.get("call-id", "")
        is_invite = "INVITE" in m.get("cseq", "").upper()
        if is_invite and self.relay.has(cid) and m.status < 300:
            if m.status >= 180:
                self.take_contact(m, addr[0], dest[0])
            self.rewrite_sdp(m, addr[0], dest[0])
        self.send(m.dump(), dest)
        if is_invite and m.status >= 300 and m.status != 401:
            log.warning("SIP  chiamata %s -> %s RIFIUTATA da %s: %s", parse_uri(m.get("from"))[0],
                        parse_uri(m.get("to"))[0], addr[0], m.start)
            if cid in self.inv_info:
                log.warning("     INVITE %s", self.inv_info[cid])
        if is_invite and self.relay.has(cid) and m.status >= 300:
            self.relay.end(cid)


# --------------------------------------------------------------------------- audio: attesa, annunci, RTP
def lin2alaw(pcm):
    pcm = max(-32768, min(32767, pcm)) >> 3
    if pcm >= 0:
        mask = 0xD5
    else:
        mask = 0x55
        pcm = -pcm - 1
    seg = 8
    for i, end in enumerate((0x1F, 0x3F, 0x7F, 0xFF, 0x1FF, 0x3FF, 0x7FF, 0xFFF)):
        if pcm <= end:
            seg = i
            break
    if seg >= 8:
        return 0x7F ^ mask
    aval = seg << 4
    aval |= (pcm >> 1) & 0xF if seg < 2 else (pcm >> seg) & 0xF
    return aval ^ mask


_G711_TAB = {}


def encode_pcm(samples, pt):
    """Campioni int16 -> G.711 (pt 0 = u-law, 8 = A-law)."""
    tab = _G711_TAB.get(pt)
    if tab is None:                                   # tabella di 65536 valori calcolata una volta sola
        f = lin2alaw if pt == 8 else lin2ulaw
        tab = _G711_TAB[pt] = bytes(f(v) for v in range(-32768, 32768))
    try:
        import numpy as np
        a = np.asarray(samples if not isinstance(samples, list) else np.array(samples, dtype=np.int64))
        a = np.clip(a.astype(np.int64), -32768, 32767) + 32768
        return np.frombuffer(tab, dtype=np.uint8)[a].tobytes()
    except ImportError:
        return bytes(tab[max(-32768, min(32767, v)) + 32768] for v in samples)


def synth_moh():
    """Melodia d'attesa originale (arpeggio dolce), 16 s in loop continuo."""
    rate, note_s = 8000, 0.5
    rnd = random.Random(7)
    scale = [262, 294, 330, 392, 440, 523, 587, 659]
    total = int(32 * note_s * rate)
    buf = [0.0] * total
    idx = 2
    for n in range(32):
        idx = max(0, min(len(scale) - 1, idx + rnd.choice((-2, -1, -1, 1, 1, 2, 3))))
        f = scale[idx] * (0.5 if n % 8 == 0 else 1)
        start = int(n * note_s * rate)
        for i in range(int(1.0 * rate)):
            t = i / rate
            env = min(1.0, t / 0.02) * math.exp(-3.2 * t)
            v = (math.sin(2 * math.pi * f * t) + 0.3 * math.sin(4 * math.pi * f * t)
                 + 0.1 * math.sin(6 * math.pi * f * t)) * env
            buf[(start + i) % total] += v
    peak = max(abs(v) for v in buf) or 1
    return [int(v / peak * 9000) for v in buf]


_AUDIO_CACHE = {}


def moh_tracks():
    """Brani d'attesa in custom/moh (in ordine alfabetico). Se non ce ne sono, c'e' solo la melodia predefinita ('')."""
    CUSTOM_MOH.mkdir(parents=True, exist_ok=True)
    t = [p for p in sorted(CUSTOM_MOH.iterdir()) if p.suffix.lower() in AUD_EXT]
    return t or [None]


_LAST_TRACK = {"name": None}


def pick_track():
    """Sceglie a caso un brano, diverso dall'ultimo usato se ce n'e' piu' d'uno."""
    t = moh_tracks()
    if len(t) > 1:
        t = [p for p in t if p is None or p.name != _LAST_TRACK["name"]] or t
    p = random.choice(t)
    _LAST_TRACK["name"] = p.name if p else None
    return p


def track_key(p):
    return (p.name, p.stat().st_mtime) if p else ("", 0)


def moh_samples(track=False):
    """Campioni (8 kHz) di un brano. track=False: il primo disponibile; None: la melodia predefinita."""
    if track is False:
        track = moh_tracks()[0]
    if track is not None:
        try:
            return load_pcm8k(track, 180)
        except Exception as e:  # noqa
            log.warning("Musica d'attesa %s non utilizzabile (%s): uso quella predefinita", track.name, e)
    return synth_moh()


def get_moh(pt, track=False):
    """Musica d'attesa gia' codificata G.711 (pt 0/8) per un brano; i brani restano in memoria."""
    if track is False:
        track = pick_track()
    key = ("moh", pt) + track_key(track)
    if key not in _AUDIO_CACHE:
        names = {track_key(p) for p in moh_tracks()}
        for k in [k for k in _AUDIO_CACHE if k[0] == "moh" and (k[2], k[3]) not in names]:
            del _AUDIO_CACHE[k]                      # brani rimossi o cambiati
        _AUDIO_CACHE[key] = encode_pcm(moh_samples(track), pt)
    return _AUDIO_CACHE[key]


class RtpStream:
    """Pacchetti RTP G.711 da 20 ms: in loop (musica) oppure una volta sola (annunci)."""

    def __init__(self, payload, pt, loop=True):
        self.data, self.pt, self.loop = payload, pt, loop
        self.silence = 0xD5 if pt == 8 else 0xFF
        self.pos = 0
        self.seq = random.randrange(65536)
        self.ts = random.randrange(2 ** 32)
        self.ssrc = random.randrange(2 ** 32)
        self.finished = not payload

    def next_packet(self):
        if self.finished:
            return None
        n = len(self.data)
        chunk = self.data[self.pos:self.pos + 160]
        if len(chunk) < 160:
            if self.loop:
                need = 160 - len(chunk)
                chunk += self.data[:need]
                self.pos = need
            else:
                chunk += bytes([self.silence]) * (160 - len(chunk))
                self.finished = True
        else:
            self.pos += 160
            if self.pos >= n:
                if self.loop:
                    self.pos = 0
                else:
                    self.finished = True
        hdr = struct.pack("!BBHII", 0x80, self.pt & 0x7F, self.seq, self.ts, self.ssrc)
        self.seq = (self.seq + 1) & 0xFFFF
        self.ts = (self.ts + 160) & 0xFFFFFFFF
        return hdr + chunk


# --------------------------------------------------------------------------- immagine a telefono inattivo e rubrica
IDLE_W, IDLE_H = 133, 65      # area immagine del 7940/7960 (documentazione Cisco)


def idle_images():
    if not CUSTOM_IDLE.is_dir():
        return []
    return sorted(p for p in CUSTOM_IDLE.iterdir() if p.suffix.lower() in IMG_EXT)


# Logo della schermata iniziale: il firmware 8.x lo scarica da logo_url e lo mostra al posto del logo Cisco.
# Formato richiesto dalla documentazione Cisco: BMP Windows a 256 colori (8 bit, senza compressione), scala di grigi.
LOGO_W, LOGO_H = 90, 56      # area del firmware per un logo personalizzato (card 'exbackground')


def logo_images():
    if not CUSTOM_LOGO.is_dir():
        return []
    return sorted(p for p in CUSTOM_LOGO.iterdir() if p.suffix.lower() in IMG_EXT)


def image_to_logo_bmp(path, w=None, h=None):
    from PIL import Image, ImageOps
    import struct
    w, h = w or int(CFG.get("logo_w", LOGO_W)), h or int(CFG.get("logo_h", LOGO_H))
    resample = getattr(Image, "Resampling", Image).LANCZOS
    dither = getattr(Image, "Dither", Image).FLOYDSTEINBERG
    im = Image.open(path).convert("RGBA")
    im = Image.alpha_composite(Image.new("RGBA", im.size, (255, 255, 255, 255)), im).convert("L")
    im.thumbnail((w, h), resample)
    canvas = Image.new("L", (w, h), 255)
    canvas.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
    canvas = ImageOps.autocontrast(canvas)
    if CFG.get("logo_invert"):
        canvas = ImageOps.invert(canvas)
    lv = 2 if int(CFG.get("logo_levels", 4)) == 2 else 4
    step = [0, 255] if lv == 2 else [0, 85, 170, 255]
    pal = Image.new("P", (1, 1))
    pal.putpalette([c for v in step for c in (v, v, v)] + [0] * (768 - 3 * len(step)))
    q = canvas.convert("RGB").quantize(palette=pal, dither=dither)
    idx = list(q.tobytes())      # indici della palette (q e' in modo 'P')
    gray = [step[i] for i in idx]                        # valore di grigio di ogni pixel
    fmt = str(CFG.get("logo_fmt", "8"))
    rows = [gray[y * w:(y + 1) * w] for y in range(h - 1, -1, -1)]      # le righe BMP vanno dal basso in alto
    data = bytearray()
    if fmt == "24":
        row = (w * 3 + 3) // 4 * 4
        for r_ in rows:
            data += b"".join(bytes((v, v, v)) for v in r_) + bytes(row - w * 3)
        bpp, ncol, palette = 24, 0, b""
    elif fmt == "4":
        row = (w * 4 + 31) // 32 * 4
        for r_ in rows:
            nib = [v // 17 for v in r_] + ([0] if w % 2 else [])
            data += bytes((nib[i] << 4) | nib[i + 1] for i in range(0, len(nib), 2)).ljust(row, b"\0")
        bpp, ncol, palette = 4, 16, b"".join(bytes((i * 17,) * 3 + (0,)) for i in range(16))
    else:
        row = (w + 3) // 4 * 4
        for r_ in rows:
            data += bytes(r_) + bytes(row - w)
        bpp, ncol, palette = 8, 256, b"".join(bytes((i, i, i, 0)) for i in range(256))   # indice = livello di grigio
    off = 14 + 40 + len(palette)
    head = b"BM" + struct.pack("<IHHI", off + len(data), 0, 0, off)
    info = struct.pack("<IiiHHIIiiII", 40, w, h, 1, bpp, 0, len(data), 2835, 2835, ncol, ncol)
    return head + info + palette + bytes(data)


def pack_cip(pixels):
    """Pixel 0..3 (0 = bianco, 3 = nero) -> stringa esadecimale CiscoIPPhoneImage:
    4 pixel per byte, il primo nei bit piu' bassi, dati continui (riempiti con 0 in coda)."""
    out = []
    for i in range(0, len(pixels), 4):
        g = list(pixels[i:i + 4])
        g += [0] * (4 - len(g))
        out.append("%02X" % (g[0] | (g[1] << 2) | (g[2] << 4) | (g[3] << 6)))
    return "".join(out)


def image_to_cip(path):
    from PIL import Image, ImageOps
    resample = getattr(Image, "Resampling", Image).LANCZOS
    dither = getattr(Image, "Dither", Image).FLOYDSTEINBERG
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    im = Image.alpha_composite(bg, im).convert("L")
    im.thumbnail((IDLE_W, IDLE_H), resample)
    canvas = Image.new("L", (IDLE_W, IDLE_H), 255)
    canvas.paste(im, ((IDLE_W - im.width) // 2, (IDLE_H - im.height) // 2))
    canvas = ImageOps.autocontrast(canvas)
    pal = Image.new("P", (1, 1))
    pal.putpalette([0, 0, 0, 85, 85, 85, 170, 170, 170, 255, 255, 255] + [0] * (768 - 12))
    q = canvas.convert("RGB").quantize(palette=pal, dither=dither)
    vals = [3 - v for v in q.getdata()]          # 0 = bianco, 3 = nero
    if CFG.get("idle_invert"):
        vals = [3 - v for v in vals]
    return pack_cip(vals)


def idle_xml(hexdata):
    return ("<CiscoIPPhoneImage>\n<Title></Title>\n<Prompt></Prompt>\n<LocationX>0</LocationX>\n"
            f"<LocationY>0</LocationY>\n<Width>{IDLE_W}</Width>\n<Height>{IDLE_H}</Height>\n"
            f"<Depth>2</Depth>\n<Data>{hexdata}</Data>\n</CiscoIPPhoneImage>\n")


ACTIVE_SIP = None


def all_extensions():
    """[(interno, nome)] da config.json e dai client registrati ora."""
    items = {}
    with CFG_LOCK:
        for ph in CFG.get("phones", {}).values():
            items[str(ph["ext"])] = ph.get("name", "")
    if ACTIVE_SIP:
        now = time.time()
        for ext, r in list(ACTIVE_SIP.reg.items()):
            if r["exp"] > now and ext not in items:
                items[ext] = ""
    return sorted(items.items(), key=lambda kv: (len(kv[0]), kv[0]))


def directory_xml():
    entries = "".join(f"<DirectoryEntry><Name>{escape(n or 'Interno ' + e)}</Name><Telephone>{escape(e)}</Telephone>"
                      "</DirectoryEntry>\n" for e, n in all_extensions())
    return ("<CiscoIPPhoneDirectory>\n<Title>Interni</Title>\n<Prompt>Scegli un interno</Prompt>\n"
            + entries + "</CiscoIPPhoneDirectory>\n")


# --------------------------------------------------------------------------- servizi XML: meteo e notizie
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
WX_URL = "https://api.open-meteo.com/v1/forecast"
_WEB_CACHE = {}
_STALE = {}

WX_CODES = {0: "sereno", 1: "prevalentemente sereno", 2: "parzialmente nuvoloso", 3: "coperto", 45: "nebbia",
            48: "nebbia con brina", 51: "pioggerella", 53: "pioggerella", 55: "pioggerella intensa",
            61: "pioggia debole", 63: "pioggia", 65: "pioggia forte", 66: "pioggia gelata", 67: "pioggia gelata",
            71: "neve debole", 73: "neve", 75: "neve forte", 77: "nevischio", 80: "rovesci", 81: "rovesci",
            82: "rovesci violenti", 85: "rovesci di neve", 86: "rovesci di neve", 95: "temporale",
            96: "temporale con grandine", 99: "temporale con grandine"}


def phone_text(t, limit=None):
    """Il display del 7940 non gestisce bene l'UTF-8: accenti italiani come e', altri simboli in ASCII."""
    import unicodedata
    t = str(t)
    for a, b in (("à", "a'"), ("è", "e'"), ("é", "e'"), ("ì", "i'"), ("ò", "o'"), ("ù", "u'"),
                 ("À", "A'"), ("È", "E'"), ("É", "E'"), ("Ì", "I'"), ("Ò", "O'"), ("Ù", "U'"),
                 ("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"), ("–", "-"), ("—", "-"), ("…", "..."), ("°", " gradi ")):
        t = t.replace(a, b)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode("ascii")
    t = re.sub(r"[ \t]+", " ", t).strip()
    if limit and len(t) > limit:
        t = t[:limit - 3].rstrip() + "..."
    return t


def web_get(url, ttl=600, timeout=6, max_stale=10800):
    import urllib.request
    now = time.time()
    hit = _WEB_CACHE.get(url)
    if hit and now - hit[0] < ttl:
        return hit[1]
    req = urllib.request.Request(url, headers={"User-Agent": "cisco-voip/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(2_000_000)
    except Exception as e:
        age = now - hit[0] if hit else None
        if hit and age < max_stale:  # rete assente: meglio dati vecchi che niente, ma lo dico
            _STALE[url] = hit[0]
            log.warning("Fonte non raggiungibile (%s: %s): uso i dati di %s", url.split("?")[0], e,
                        time.strftime("%d/%m %H:%M", time.localtime(hit[0])))
            return hit[1]
        raise
    _WEB_CACHE[url] = (now, data)
    _STALE.pop(url, None)
    return data


def stale_note(*urls):
    ts = [_STALE[u] for u in urls if u in _STALE]
    return "Dati vecchi del " + time.strftime("%d/%m %H:%M", time.localtime(min(ts))) if ts else ""


def xml_text_page(title, text, prompt=""):
    return (f"<CiscoIPPhoneText>\n<Title>{escape(phone_text(title, 32))}</Title>\n"
            f"<Prompt>{escape(phone_text(prompt, 32))}</Prompt>\n<Text>{escape(phone_text(text, 3000))}</Text>\n"
            "</CiscoIPPhoneText>\n")


def xml_menu(title, prompt, items):
    out = [f"<CiscoIPPhoneMenu>\n<Title>{escape(phone_text(title, 32))}</Title>\n"
           f"<Prompt>{escape(phone_text(prompt, 32))}</Prompt>\n"]
    for name, url in items[:99]:
        out.append(f"<MenuItem><Name>{escape(phone_text(name, 60))}</Name><URL>{escape(url)}</URL></MenuItem>\n")
    out.append("</CiscoIPPhoneMenu>\n")
    return "".join(out)


def weather_fetch():
    """(luogo, dati, indirizzo) oppure None se la citta' non esiste."""
    city = str(CFG.get("weather_city", "") or "Roma").strip()
    from urllib.parse import urlencode
    g = json.loads(web_get(GEO_URL + "?" + urlencode({"name": city, "count": 1, "language": "it"}), ttl=86400))
    if not g.get("results"):
        return None
    r = g["results"][0]
    q = urlencode({"latitude": r["latitude"], "longitude": r["longitude"], "timezone": "auto", "forecast_days": 3,
                   "current": "temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
                   "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
    wurl = WX_URL + "?" + q
    return r, json.loads(web_get(wurl, ttl=900)), wurl


def weather_xml():
    city = str(CFG.get("weather_city", "") or "Roma").strip()
    got = weather_fetch()
    if not got:
        return xml_text_page("Meteo", f"Citta' non trovata: {city}. Cambiala nel tab Servizi.")
    r, w, wurl = got
    c, d = w["current"], w["daily"]
    def dm(iso):                      # "2026-10-14" -> "14/10"
        return f"{iso[8:10]}/{iso[5:7]}"
    lines = [f"Ora ({c.get('time', '')[-5:]}): {c['temperature_2m']:.0f} gradi, {WX_CODES.get(c['weather_code'], '')}",
             f"Vento {c['wind_speed_10m']:.0f} km/h, umidita' {c['relative_humidity_2m']}%", ""]
    giorni = ("Oggi", "Domani", "Dopodomani")
    for i in range(min(3, len(d["time"]))):
        pr = d.get("precipitation_probability_max", [None] * 3)[i]
        lines.append(f"{giorni[i]} {dm(d['time'][i])}: {d['temperature_2m_min'][i]:.0f}/{d['temperature_2m_max'][i]:.0f} gradi, "
                     f"{WX_CODES.get(d['weather_code'][i], '')}" + (f", pioggia {pr}%" if pr is not None else ""))
    lines.append("")
    lines.append(f"Pagina creata {time.strftime('%d/%m %H:%M')}, dati del {dm(c.get('time', '----------'))} {c.get('time', '')[-5:]}")
    note = stale_note(wurl)
    return xml_text_page("Meteo " + r.get("name", city), "\n".join(lines) + (f"\n\n({note})" if note else ""))


def parse_feed(data):
    import html
    import xml.etree.ElementTree as ET
    root = ET.fromstring(data)
    items = []
    for it in root.iter():
        tag = it.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        f = {c.tag.split("}")[-1]: (c.text or "") for c in it}
        desc = f.get("description") or f.get("summary") or f.get("content") or ""
        desc = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(desc)))
        ts = 0.0
        raw = f.get("pubDate") or f.get("published") or f.get("updated") or f.get("date") or ""
        try:
            from email.utils import parsedate_to_datetime
            ts = parsedate_to_datetime(raw).timestamp()
        except Exception:  # noqa
            try:
                from datetime import datetime
                ts = datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).timestamp()
            except Exception:  # noqa
                pass
        items.append((html.unescape(f.get("title", "")).strip(), re.sub(r"\s+", " ", desc).strip(), ts))
    if any(i[2] for i in items):
        items.sort(key=lambda i: -i[2])          # le piu' recenti per prime, qualunque sia l'ordine del feed
    return items


def when_label(ts):
    if not ts:
        return ""
    t = time.localtime(ts)
    d = time.strftime("%d/%m", t)
    return time.strftime("%H:%M ", t) if d == time.strftime("%d/%m") else d + " "


def feeds():
    return [f for f in CFG.get("news_feeds", []) if isinstance(f, dict) and f.get("url")]


def news_xml(base, fi):
    fl = feeds()
    if not fl:
        return xml_text_page("Notizie", "Nessun feed RSS configurato: aggiungilo nel tab Servizi.")
    if fi is None:
        if len(fl) == 1:
            fi = 0
        else:
            return xml_menu("Notizie", "Scegli la fonte",
                            [(f.get("name") or f["url"], f"{base}/news.xml?f={i}") for i, f in enumerate(fl)])
    f = fl[fi]
    items = parse_feed(web_get(f["url"], ttl=300))[:15]
    if not items:
        return xml_text_page(f.get("name", "Notizie"), "Nessuna notizia trovata nel feed.")
    return xml_menu(f.get("name", "Notizie"), stale_note(f["url"]) or "Scegli una notizia",
                    [(when_label(ts) + t, f"{base}/article.xml?f={fi}&i={i}") for i, (t, d, ts) in enumerate(items)])


def article_xml(fi, i):
    f = feeds()[fi]
    t, d, ts = parse_feed(web_get(f["url"], ttl=300))[i]
    return xml_text_page(f.get("name", "Notizie"), (when_label(ts) + t).strip() + "\n\n" + d)


def services_menu_xml(base):
    items = [("Rubrica interni", f"{base}/directory.xml"), ("Meteo", f"{base}/weather.xml")]
    if feeds():
        items.append(("Notizie", f"{base}/news.xml"))
    return xml_menu("Servizi", "Scegli un servizio", items)


class IdleHttpServer(threading.Thread):
    """Piccolo server web per i servizi XML del telefono: /idle.xml e /directory.xml."""

    def __init__(self, port):
        super().__init__(daemon=True)
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        outer = self
        outer.counter = 0
        outer.cache = {}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                path = self.path.split("?")[0]
                body, code = b"", 200
                log.info("HTTP richiesta da %s: GET %s | Host: %s | %s", self.client_address[0], self.path,
                         self.headers.get("Host", "-"), (self.headers.get("User-Agent") or "-")[:40])
                try:
                    if path == "/idle.xml":
                        imgs = idle_images()
                        if not imgs:
                            raise FileNotFoundError("nessuna immagine in custom/idle")
                        img = imgs[outer.counter % len(imgs)]
                        outer.counter += 1
                        key = (str(img), img.stat().st_mtime, CFG.get("idle_invert"))
                        if key not in outer.cache:
                            for k_ in [k_ for k_ in outer.cache if k_[0] != "logo"]:
                                outer.cache.pop(k_)
                            outer.cache[key] = idle_xml(image_to_cip(img))
                        body = outer.cache[key].encode()
                    elif path == "/logo.bmp":
                        imgs = logo_images()
                        if not imgs:
                            raise FileNotFoundError("nessuna immagine in custom/logo")
                        img = imgs[0]
                        key = ("logo", str(img), img.stat().st_mtime, CFG.get("logo_invert"), CFG.get("logo_levels"), CFG.get("logo_fmt"),
                               CFG.get("logo_w"), CFG.get("logo_h"))
                        if key not in outer.cache:
                            outer.cache[key] = image_to_logo_bmp(img)
                        body = outer.cache[key]
                    elif path == "/directory.xml":
                        body = directory_xml().encode()
                    elif path in ("/services.xml", "/weather.xml", "/news.xml", "/article.xml"):
                        from urllib.parse import urlparse, parse_qs
                        q = parse_qs(urlparse(self.path).query)
                        # il 7940 manda l'header Host senza la porta: la rimetto io, altrimenti le voci del menu vanno alla porta 80
                        hh = (self.headers.get("Host") or SERVER_IP).rsplit(":", 1)[0]
                        base = f"http://{hh}:{outer.port}"
                        try:
                            if path == "/services.xml":
                                x = services_menu_xml(base)
                            elif path == "/weather.xml":
                                x = weather_xml()
                            elif path == "/news.xml":
                                x = news_xml(base, int(q["f"][0]) if "f" in q else None)
                            else:
                                x = article_xml(int(q["f"][0]), int(q["i"][0]))
                        except (OSError, ValueError, KeyError, IndexError, json.JSONDecodeError) as e:
                            log.warning("Servizio %s non disponibile: %s", path, e)
                            x = xml_text_page("Servizio non disponibile", "Il server non riesce a raggiungere "
                                              "Internet o la fonte non risponde. Riprova tra poco.")
                        except Exception as e:  # noqa
                            log.warning("Servizio %s: dati non leggibili (%s)", path, e)
                            x = xml_text_page("Servizio non disponibile", "Dati non leggibili dalla fonte.")
                        body = x.encode()
                        if path == "/services.xml":
                            log.info("HTTP menu inviato: %s", ", ".join(re.findall(r"<URL>(.*?)</URL>", x)))
                    else:
                        body, code = b"cisco_voip", 200
                    log.info("HTTP %-15s chiede %-14s OK", self.client_address[0], path)
                except ImportError:
                    log.warning("HTTP %s chiede %s: manca Pillow (pip install pillow)", self.client_address[0], path)
                    body, code = b"manca Pillow", 500
                except Exception as e:  # noqa
                    log.warning("HTTP %s chiede %s: %s", self.client_address[0], path, e)
                    body, code = str(e).encode(), 404
                self.send_response(code)
                self.send_header("Content-Type", "image/bmp" if path == "/logo.bmp" and code == 200 else
                                 "text/xml" if path.endswith(".xml") and code == 200 else "text/plain")
                self.send_header("Content-Length", str(len(body)))
                # il telefono non deve tenere copie vecchie delle pagine (meteo, notizie, rubrica)
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

        ThreadingHTTPServer.daemon_threads = True
        self.httpd = ThreadingHTTPServer(("0.0.0.0", port), H)
        self.port = port

    def run(self):
        self.httpd.serve_forever(poll_interval=0.5)

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:  # noqa
            pass


# --------------------------------------------------------------------------- interno di servizio: elenco degli interni
DIGITS_IT = ["zero", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove"]


def say_digits(ext):
    return " ".join(DIGITS_IT[int(c)] for c in ext if c.isdigit())


def directory_text():
    own = str(CFG.get("directory_ext", ""))
    items = [(e, n) for e, n in all_extensions() if e != own]
    if not items:
        return "Nessun interno disponibile."
    parts = ["Elenco degli interni."]
    for e, n in items:
        parts.append(f"Interno {say_digits(e)}" + (f", {n}." if n else "."))
    if CFG.get("info_enabled", True):
        for k, label in (("news", "le notizie"), ("weather", "il meteo"), ("time", "l'ora e la data"), ("music", "la musica")):
            e = str(info_exts().get(k, ""))
            if e:
                parts.append(f"Per {label}, interno {say_digits(e)}.")
    parts.append("Fine dell'elenco.")
    return " ".join(parts)


_PIPER = {"key": None, "voice": None}
_PIPER_LOCK = threading.Lock()


def piper_model_path():
    m = str(CFG.get("piper_model") or "")
    if not m:
        return None
    return Path(m) if m.lower().endswith(".onnx") else Path(str(CFG.get("piper_dir") or BASE)) / (m + ".onnx")


_UNI = ["zero", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove", "dieci", "undici", "dodici",
        "tredici", "quattordici", "quindici", "sedici", "diciassette", "diciotto", "diciannove"]
_DEC = ["", "", "venti", "trenta", "quaranta", "cinquanta", "sessanta", "settanta", "ottanta", "novanta"]


def it_number(n):
    """Numero intero (anche grande) in lettere italiane: 2026 -> duemilaventisei."""
    if n < 0:
        return "meno " + it_number(-n)
    if n < 20:
        return _UNI[n]
    if n < 100:
        t, u = divmod(n, 10)
        w = _DEC[t]
        return w if u == 0 else (w[:-1] if u in (1, 8) else w) + _UNI[u]
    if n < 1000:
        c, r = divmod(n, 100)
        w = "cento" if c == 1 else _UNI[c] + "cento"
        if r == 0:
            return w
        if 80 <= r < 90:
            w = w[:-1]
        return w + it_number(r)
    if n < 1000000:
        k, r = divmod(n, 1000)
        w = "mille" if k == 1 else it_number(k) + "mila"
        return w + (it_number(r) if r else "")
    if n < 10 ** 9:
        m, r = divmod(n, 1000000)
        w = "un milione" if m == 1 else it_number(m) + " milioni"
        return w + (" " + it_number(r) if r else "")
    return " ".join(it_number(int(c)) for c in str(n))


def tts_prepare(text):
    """Scrive in lettere cio' che la voce legge male: numeri, percentuali, gradi, simboli."""
    t = text
    t = re.sub(r"(\d+)\s*°\s*C\b", r"\1 gradi", t)
    t = t.replace("°", " gradi").replace("%", " per cento").replace("&", " e ")
    t = re.sub(r"(\d+)\s*km/h", r"\1 chilometri orari", t)
    t = re.sub(r"(\d+)\s*mm\b", r"\1 millimetri", t)
    t = re.sub(r"€\s*(\d+)", r"\1 euro", t)
    t = re.sub(r"(\d+)\s*€", r"\1 euro", t)
    t = re.sub(r"(?<![\w])-(?=\d)", "meno ", t)

    t = re.sub(r"\b\d{1,3}(?:\.\d{3})+\b", lambda m: m.group(0).replace(".", ""), t)   # 1.250 = milleduecentocinquanta

    def dec(m):
        a, b = m.group(1), m.group(2)
        fr = it_number(int(b)) if len(b) <= 2 and not b.startswith("0") else " ".join(it_number(int(c)) for c in b)
        return it_number(int(a)) + " virgola " + fr
    t = re.sub(r"(\d+)[.,](\d+)", dec, t)
    t = re.sub(r"\d+", lambda m: it_number(int(m.group(0))), t)
    return re.sub(r"[ \t]{2,}", " ", t)


def voice_to_8k(path, maxsec=180):
    """WAV della voce -> campioni a 8 kHz pensati per il telefono: filtro anti-aliasing vero, meno bassi inutili,
    un po' di presenza sulle consonanti e volume livellato. Ritorna None se non puo' (poi si usa il metodo semplice)."""
    try:
        import numpy as np
    except ImportError:
        return None
    try:
        with wave.open(str(path), "rb") as w:
            ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if sw != 2:
                return None
            raw = w.readframes(min(n, int(maxsec * rate)))
        x = np.frombuffer(raw, dtype="<i2").astype(np.float64)
        if ch > 1:
            x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
        if len(x) < 100:
            return None
        spec = np.fft.rfft(x)
        f = np.fft.rfftfreq(len(x), 1.0 / rate)
        ff = np.maximum(f, 1.0)
        gain = 1.0 / (1.0 + (140.0 / ff) ** 4)                        # taglio dei bassi sotto ~140 Hz
        gain *= 1.0 + 0.55 * np.exp(-(((f - 2500.0) / 900.0) ** 2))   # presenza: consonanti piu' chiare
        gain *= 1.0 / (1.0 + (f / 3600.0) ** 12)                      # taglio sopra ~3.6 kHz (banda del telefono)
        y = np.fft.irfft(spec * gain, n=len(x))
        m = int(len(y) * 8000.0 / rate)
        y = np.interp(np.arange(m) * (rate / 8000.0), np.arange(len(y)), y)
        peak = float(np.max(np.abs(y))) or 1.0
        act = y[np.abs(y) > 0.05 * peak]
        rms = float(np.sqrt(np.mean(act ** 2))) if len(act) else peak
        y = y * (3200.0 / max(rms, 1.0))                              # livello costante di parlato
        y = 26000.0 * np.tanh(y / 26000.0)                            # limitatore dolce: niente scrocchi
        return [int(v) for v in np.clip(y, -32768, 32767)]
    except Exception as e:  # noqa
        log.warning("Elaborazione della voce non riuscita (%s): uso il metodo semplice", e)
        return None


def piper_synth(v, text, out):
    """Sintesi Piper con velocita' e pause tra le frasi regolabili. True se ha scritto il file."""
    try:
        from piper import SynthesisConfig
        spd = max(0.5, min(1.6, float(CFG.get("voice_speed", 0.95) or 1.0)))
        cfg = SynthesisConfig(length_scale=1.0 / spd)
        pause = max(0.0, min(2.0, float(CFG.get("voice_pause", 0.35))))
        chunks = list(v.synthesize(text, syn_config=cfg))
        if not chunks:
            return False
        rate = chunks[0].sample_rate
        sil = b"\0\0" * int(rate * pause)
        with wave.open(str(out), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            for i, c in enumerate(chunks):
                wf.writeframes(c.audio_int16_bytes)
                if i + 1 < len(chunks):
                    wf.writeframes(sil)
        return True
    except Exception as e:  # noqa
        log.info("Piper: sintesi con pause non disponibile (%s), uso quella semplice", e)
        return False


def piper_inprocess(text, out):
    """Piper dentro al programma: la voce si carica una volta sola, poi ogni frase richiede pochi secondi."""
    path = piper_model_path()
    if not path:
        return False
    try:
        from piper import PiperVoice
    except ImportError:
        return False
    if not path.exists():
        log.warning("Piper: non trovo il file della voce %s", path)
        return False
    try:
        with _PIPER_LOCK:
            if _PIPER["key"] != str(path):
                t0 = time.time()
                _PIPER["voice"], _PIPER["key"] = PiperVoice.load(str(path)), str(path)
                log.info("Piper: voce caricata in %.1f s", time.time() - t0)
            v = _PIPER["voice"]
            if not piper_synth(v, text, out):
                with wave.open(str(out), "wb") as wf:
                    if hasattr(v, "synthesize_wav"):
                        v.synthesize_wav(text, wf)
                    else:                                   # versioni vecchie di piper-tts
                        v.synthesize(text, wf)
        return out.exists() and out.stat().st_size > 1000
    except Exception as e:  # noqa
        log.warning("Piper (in memoria) non riuscito: %s", e)
        return False


def tts_wav(text):
    """Genera un file WAV con la voce di sistema. Ritorna il percorso o None."""
    cache_dir = BASE / "cache"
    cache_dir.mkdir(exist_ok=True)
    text = tts_prepare(text)
    voice = "piper:" + str(CFG.get("piper_model") or "") if CFG.get("piper_model") else "sistema"
    voice += "|v3|%s|%s" % (CFG.get("voice_speed"), CFG.get("voice_pause"))
    out = cache_dir / ("annuncio_%s.wav" % hashlib.md5((voice + "|" + text).encode()).hexdigest()[:12])
    if out.exists() and out.stat().st_size > 1000:
        return out
    for old in cache_dir.glob("annuncio_*"):            # le notizie cambiano: butto i file vecchi di tre giorni
        try:
            if time.time() - old.stat().st_mtime > 3 * 86400:
                old.unlink()
        except OSError:
            pass
    quiet = {"creationflags": 0x08000000} if os.name == "nt" else {}
    if CFG.get("piper_model") and not (CFG.get("tts_command") or "").strip() and not CFG.get("piper_exe"):
        if piper_inprocess(text, out):
            return out
    if CFG.get("piper_model") and not (CFG.get("tts_command") or "").strip():
        try:
            exe = [str(CFG["piper_exe"])] if CFG.get("piper_exe") else [sys.executable, "-m", "piper"]
            cmdp = exe + ["-m", str(CFG["piper_model"]), "-f", str(out)]
            pdir = str(CFG.get("piper_dir") or BASE)
            if CFG.get("piper_dir"):
                cmdp += ["--data-dir", pdir]
            r = subprocess.run(cmdp, input=text.encode("utf-8"), cwd=pdir, capture_output=True, timeout=180, **quiet)
            if out.exists() and out.stat().st_size > 1000:
                return out
            log.warning("Piper non ha prodotto l'audio (%s): uso la voce di sistema",
                        (r.stderr or b"").decode("utf-8", "replace").strip()[-200:] or f"codice {r.returncode}")
        except Exception as e:  # noqa
            log.warning("Piper non disponibile (%s): uso la voce di sistema", e)
    try:
        cmd = (CFG.get("tts_command") or "").strip()
        if cmd:
            q = (lambda x: subprocess.list2cmdline([x])) if os.name == "nt" else shlex.quote
            subprocess.run(cmd.replace("{out}", q(str(out))).replace("{text}", q(text)),
                           shell=True, timeout=120, capture_output=True, **quiet)
        elif os.name == "nt":
            esc = lambda x: x.replace("'", "''")
            ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::NotSet, "
                  "[System.Speech.Synthesis.VoiceAge]::NotSet, 0, [System.Globalization.CultureInfo]'it-IT') } catch {}; "
                  f"$s.SetOutputToWaveFile('{esc(str(out))}'); $s.Speak('{esc(text)}'); $s.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           timeout=120, capture_output=True, **quiet)
        elif shutil.which("espeak-ng") or shutil.which("espeak"):
            subprocess.run([shutil.which("espeak-ng") or shutil.which("espeak"), "-v", "it", "-s", "150",
                            "-w", str(out), text], timeout=120, capture_output=True)
        elif sys.platform == "darwin" and shutil.which("say"):
            subprocess.run(["say", "-v", "Alice", "--file-format=WAVE", "--data-format=LEI16@8000",
                            "-o", str(out), text], timeout=120, capture_output=True)
    except Exception as e:  # noqa
        log.warning("Sintesi vocale non riuscita: %s", e)
    return out if out.exists() and out.stat().st_size > 1000 else None


_BED = {}


def music_bed(track=False):
    """Campioni di un brano d'attesa (default: uno a caso), tenuti in memoria. Ritorna (campioni, chiave)."""
    if track is False:
        track = pick_track()
    k = track_key(track)
    if k not in _BED:
        if len(_BED) > 6:
            _BED.clear()
        import array
        _BED[k] = array.array("h", [max(-32768, min(32767, int(v))) for v in moh_samples(track)])   # 2 byte a campione, non una lista di oggetti
    return _BED[k], k


def with_music(voice, track=False):
    """Voce con la musica d'attesa sotto: 3 secondi di musica, poi la voce con musica bassa, poi altri 3 secondi."""
    bed, _ = music_bed(track)
    if not bed:
        return voice
    lead = tail = 24000
    total = lead + len(voice) + tail
    ramp = 4000
    try:
        import numpy as np
        i = np.arange(total)
        g = np.full(total, 0.5)
        r1 = (i >= lead - ramp) & (i < lead)
        g[r1] = 0.5 - 0.39 * (i[r1] - (lead - ramp)) / ramp
        g[(i >= lead) & (i < lead + len(voice))] = 0.11
        r2 = (i >= lead + len(voice)) & (i < lead + len(voice) + ramp)
        g[r2] = 0.11 + 0.39 * (i[r2] - lead - len(voice)) / ramp
        v = np.zeros(total)
        v[lead:lead + len(voice)] = np.asarray(voice, dtype=np.float64)
        m = np.frombuffer(bed, dtype=np.int16) if hasattr(bed, "typecode") else np.asarray(bed, dtype=np.int16)
        x = v + (m[i % len(m)] * g).astype(np.int64)
        out = np.clip(x, -32768, 32767).astype(np.int64)
        n = min(4000, len(out))
        out[-n:] = (out[-n:] * (np.arange(n)[::-1] / 4000)).astype(np.int64)
        return out.tolist()
    except ImportError:
        pass
    out = []
    nb = len(bed)
    for i in range(total):
        if i < lead - ramp:
            g = 0.5
        elif i < lead:                              # abbasso la musica prima che parli la voce
            g = 0.5 - 0.39 * (i - (lead - ramp)) / ramp
        elif i < lead + len(voice):
            g = 0.11
        elif i < lead + len(voice) + ramp:          # la musica risale quando finisce la voce
            g = 0.11 + 0.39 * (i - lead - len(voice)) / ramp
        else:
            g = 0.5
        v = voice[i - lead] if lead <= i < lead + len(voice) else 0
        m = int(bed[i % nb] * g)
        x = v + m
        out.append(32767 if x > 32767 else -32768 if x < -32768 else x)
    # dissolvenza finale
    for k in range(min(4000, len(out))):
        out[-1 - k] = int(out[-1 - k] * k / 4000)
    return out


def announcement_audio(pt, text=None, music=None):
    text = text or directory_text()
    music = bool(CFG.get("info_music", True)) if music is None else bool(music)
    track = pick_track() if music else None
    key = ("ann", hashlib.md5(text.encode()).hexdigest(), pt, music, track_key(track) if music else None,
           CFG.get("voice_speed"), CFG.get("voice_pause"), CFG.get("voice_polish", True), CFG.get("piper_model"))
    if key not in _AUDIO_CACHE:
        skey = ("annS",) + key[:2] + key[3:]            # stessi campioni per u-law e A-law: la parte pesante si fa una volta
        if skey not in _AUDIO_CACHE:
            wav = tts_wav(text)
            if wav:
                vs = voice_to_8k(wav, 180) if CFG.get("voice_polish", True) else None
                samples = [0] * 2400 + (vs if vs else load_pcm8k(wav, 180)) + [0] * 2400
                if music:
                    try:
                        t0 = time.time()
                        samples = with_music(samples, track)
                        if time.time() - t0 > 3:
                            log.info("Musica di sottofondo: mix pronto in %.1f s", time.time() - t0)
                    except Exception as e:  # noqa
                        log.warning("Musica di sottofondo non riuscita (%s): leggo solo la voce", e)
            else:
                log.warning("Annuncio degli interni: nessuna voce disponibile. Su Windows serve la sintesi vocale "
                            "di sistema (SAPI), su Linux installa espeak-ng, oppure imposta tts_command in config.json.")
                tone = [int(6000 * math.sin(2 * math.pi * 440 * i / 8000)) for i in range(2000)]
                samples = [0] * 2400 + tone + [0] * 800 + tone + [0] * 2400
            _AUDIO_CACHE[skey] = samples
        _AUDIO_CACHE[key] = encode_pcm(_AUDIO_CACHE[skey], pt)
        for tag in ("ann", "annS"):
            old = [k for k in _AUDIO_CACHE if k[0] == tag]     # le notizie cambiano: tengo solo gli ultimi annunci
            for k in old[:-40 if tag == "ann" else -12]:
                del _AUDIO_CACHE[k]
    return _AUDIO_CACHE[key]


def bind_rtp_socket():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for _ in range(300):
        try:
            s.bind(("0.0.0.0", random.randrange(30000, 31000, 2)))
            return s
        except OSError:
            continue
    s.bind(("0.0.0.0", 0))
    return s


class ServiceCall(threading.Thread):
    """Chiamata verso l'interno di servizio: il server risponde, legge l'elenco e chiude."""

    def __init__(self, srv, m, addr, kind="directory"):
        super().__init__(daemon=True)
        self.srv, self.m, self.addr, self.kind = srv, m, addr, kind
        self.ext = parse_uri(m.uri)[0]
        self.cid = m.get("call-id", "")
        self.stop_event = threading.Event()
        self.cancelled = self.answered = False
        self.local = local_ip_for(addr[0])
        srv.my_ips.add(self.local)
        curi = m.get("contact", "")
        mm = re.search(r"<([^>]+)>", curi)
        self.contact_uri = mm.group(1) if mm else curi.split(";")[0].strip()
        _, ch, cp = parse_uri(curi)
        self.dest = (ch, cp or 5060) if ch == addr[0] else addr

    def parse_offer(self):
        if not self.m.body or "sdp" not in self.m.get("content-type", "").lower():
            return None
        ip = port = None
        pts, sess_ip, sec = [], None, "s"
        for ln in self.m.body.decode("utf-8", "replace").replace("\r\n", "\n").split("\n"):
            if ln.startswith("m="):
                if ln.startswith("m=audio") and not pts:
                    sec = "audio"
                    parts = ln.split(" ")
                    try:
                        port = int(parts[1])
                    except (IndexError, ValueError):
                        return None
                    pts = parts[3:]
                else:
                    sec = "other"
            elif ln.startswith("c=IN IP4 "):
                if sec == "s":
                    sess_ip = ln.split()[2]
                elif sec == "audio":
                    ip = ln.split()[2]
        ip = ip or sess_ip
        pt = 0 if "0" in pts else 8 if "8" in pts else None
        return (ip, port, pt) if ip and port and pt is not None and ip != "0.0.0.0" else None

    def send_bye(self):
        tag = reply_tag(self.m)
        msg = (f"BYE {self.contact_uri} SIP/2.0\r\nVia: SIP/2.0/UDP {self.local}:{self.srv.port};"
               f"branch=z9hG4bK{secrets.token_hex(6)}\r\nMax-Forwards: 70\r\n"
               f"From: {self.m.get('to', '')};tag={tag}\r\nTo: {self.m.get('from', '')}\r\n"
               f"Call-ID: {self.cid}\r\nCSeq: 1 BYE\r\nContent-Length: 0\r\n\r\n")
        self.srv.send(msg.encode(), self.dest)

    def run(self):
        m, srv = self.m, self.srv
        sock = None
        try:
            offer = self.parse_offer()
            if not offer:
                srv.send(make_reply(m, 488, "Not Acceptable Here"), self.addr)
                return
            ip, port, pt = offer
            srv.send(make_reply(m, 180, "Ringing"), self.addr)
            music_line = self.kind == "music"
            caller = parse_uri(m.get("from"))[0]
            if music_line:
                audio = get_moh(pt)
            elif self.kind == "messages":
                audio = vm_listen_audio(pt, caller)
            else:
                audio = announcement_audio(pt, prepared_text(self.kind))
            if self.cancelled or self.stop_event.is_set():
                srv.send(make_reply(m, 487, "Request Terminated"), self.addr)
                return
            sock = bind_rtp_socket()
            sock.setblocking(False)
            sdp = (f"v=0\r\no=cisco_voip 1 1 IN IP4 {self.local}\r\ns=Interni\r\nc=IN IP4 {self.local}\r\nt=0 0\r\n"
                   f"m=audio {sock.getsockname()[1]} RTP/AVP {pt}\r\n"
                   f"a=rtpmap:{pt} {'PCMA' if pt == 8 else 'PCMU'}/8000\r\na=ptime:20\r\na=sendrecv\r\n")
            ext = self.ext
            self.answered = True
            srv.send(make_reply(m, 200, "OK", [f"Contact: <sip:{ext}@{self.local}:{srv.port}>",
                                               "Content-Type: application/sdp"], body=sdp), self.addr)
            log.info("SIP  %s: lettura in corso per %s", SERVICE_LABEL.get(self.kind, self.kind), self.addr[0])
            st, dst, nxt = RtpStream(audio, pt, loop=False), (ip, port), time.monotonic()
            deadline = time.monotonic() + 1800            # la linea musica si chiude da sola dopo mezz'ora
            while not self.stop_event.is_set():
                if st.finished:
                    if not music_line or time.monotonic() > deadline:
                        break
                    tr = pick_track()                      # finito il brano ne parte un altro, a caso
                    log.info("SIP  musica: ora suona \"%s\"", tr.name if tr else "predefinita")
                    st = RtpStream(get_moh(pt, tr), pt, loop=False)
                now = time.monotonic()
                if now >= nxt:
                    pkt = st.next_packet()
                    if pkt:
                        try:
                            sock.sendto(pkt, dst)
                        except OSError:
                            pass
                    nxt += 0.02
                    if now - nxt > 0.2:
                        nxt = now
                    continue
                try:
                    _, a = sock.recvfrom(2048)
                    if a[0] == dst[0]:
                        dst = a                    # ricorda la porta da cui arriva davvero
                except (BlockingIOError, OSError):
                    time.sleep(min(0.004, max(0.0, nxt - now)))
            if self.kind == "messages" and not self.stop_event.is_set():
                vm_mark_heard(caller)
                srv.mwi_notify(caller)
            if not self.stop_event.is_set():
                time.sleep(0.4)
                self.send_bye()
        except Exception as e:  # noqa
            log.error("Chiamata di servizio: %s", e)
        finally:
            srv.services.pop(self.cid, None)
            if sock:
                sock.close()


JINGLES = {"tre_note": "Aeroporto (tre note discendenti)", "din_don": "Din-don (due note)",
           "gong": "Gong", "salita": "Quattro note ascendenti", "file": "File mio (WAV/MP3)"}
CUSTOM_JINGLE = BASE / "custom" / "jingle"


def _bell(freqs, dur=0.5, decay=5.0, gap=0.3, amp=9000, harm=(1.0, 0.35, 0.12)):
    import math
    out = []
    for f in freqs:
        n = int(8000 * dur)
        for i in range(n):
            t = i / 8000.0
            env = math.exp(-decay * t) * min(1.0, i / 40.0)
            v = sum(h * math.sin(2 * math.pi * f * (k + 1) * t) for k, h in enumerate(harm))
            out.append(int(amp * env * v))
    return out + [0] * int(8000 * gap)


def chime_samples(kind=None):
    """Jingle prima dell'annuncio, 8 kHz int16."""
    kind = kind or CFG.get("page_all_jingle", "tre_note")
    if kind == "file":
        try:
            f = Path(CFG.get("page_all_file", ""))
            if f.is_file():
                return list(load_pcm8k(f, 8))
            log.warning("ANNUNCIO: file del jingle non trovato, uso quello predefinito")
        except Exception as e:  # noqa
            log.warning("ANNUNCIO: jingle personalizzato non utilizzabile (%s), uso quello predefinito", e)
        kind = "tre_note"
    if kind == "din_don":
        return _bell([880.0, 659.3], dur=0.7, decay=3.5, gap=0.35)
    if kind == "gong":
        return _bell([196.0], dur=2.2, decay=1.6, gap=0.3, amp=12000, harm=(1.0, 0.6, 0.4, 0.25))
    if kind == "salita":
        return _bell([523.3, 659.3, 784.0, 1046.5], dur=0.38, decay=6.0, gap=0.3)
    return _bell([784.0, 659.3, 523.3])


class PageCall(ServiceCall):
    """Annuncio a tutti: chi compone il codice (es. 700) parla e la voce, preceduta dal jingle, arriva in vivavoce
    sulla linea interfono di tutti gli altri telefoni. Solo in un senso (come un altoparlante)."""

    def __init__(self, srv, m, addr, kind="pageall"):
        super().__init__(srv, m, addr, kind)
        self.q = queue.Queue()
        self.legs = {}                                # call-id -> dati della chiamata verso un telefono
        self.t_start = time.monotonic()

    def phone_msg(self, m, addr):
        srv = self.srv
        if m.method == "BYE":
            srv.send(make_reply(m, 200, "OK"), addr)
            self.stop_event.set()
        elif m.method == "CANCEL":
            srv.send(make_reply(m, 200, "OK"), addr)
            if not self.answered:
                self.cancelled = True
            self.stop_event.set()
        elif m.method == "INVITE" and "tag=" in m.get("to", "") and self.answered:
            srv.send(make_reply(m, 200, "OK", [f"Contact: <sip:{self.ext}@{self.local}:{srv.port}>",
                                               "Content-Type: application/sdp"], body=self.sdp_a), addr)
        elif m.method == "OPTIONS":
            srv.send(make_reply(m, 200, "OK"), addr)
        elif m.method != "ACK":
            srv.send(make_reply(m, 405, "Method Not Allowed"), addr)

    def targets(self):
        pf = str(CFG.get("intercom_prefix", "7"))
        caller = parse_uri(self.m.get("from"))[0]
        now = time.time()
        live = {e for e, r in list(self.srv.reg.items()) if r["exp"] > now}
        line2 = [e for e in live if e.startswith(pf) and len(e) > len(pf) and e[len(pf):] in live and e[len(pf):] != caller]
        if line2:
            return sorted(line2)
        return sorted(e for e in live if e != caller and not (e.startswith(pf) and e[len(pf):] in live))

    def leg_invite(self, ext):
        srv = self.srv
        dest = srv.lookup(ext)
        if not dest:
            return
        loc = local_ip_for(dest[0])
        srv.my_ips.add(loc)
        cid = secrets.token_hex(8) + "@page"
        leg = {"ext": ext, "dest": dest, "cid": cid, "local": loc, "ftag": secrets.token_hex(4), "state": "calling",
               "to": f"<sip:{ext}@{dest[0]}:{dest[1]}>", "ruri": f"sip:{ext}@{dest[0]}:{dest[1]}", "media": None, "cseq": 1}
        self.legs[cid] = leg
        srv.outcalls[cid] = self
        pt = self.pt
        sdp = (f"v=0\r\no=cisco_voip 1 1 IN IP4 {loc}\r\ns=Annuncio\r\nc=IN IP4 {loc}\r\nt=0 0\r\n"
               f"m=audio {self.sb.getsockname()[1]} RTP/AVP {pt}\r\na=rtpmap:{pt} {'PCMA' if pt == 8 else 'PCMU'}/8000\r\n"
               "a=ptime:20\r\na=sendrecv\r\n")
        msg = (f"INVITE {leg['ruri']} SIP/2.0\r\nVia: SIP/2.0/UDP {loc}:{srv.port};rport;branch=z9hG4bK{secrets.token_hex(6)}\r\n"
               f"Max-Forwards: 70\r\nFrom: \"Annuncio\" <sip:{self.ext}@{loc}>;tag={leg['ftag']}\r\nTo: {leg['to']}\r\n"
               f"Call-ID: {cid}\r\nCSeq: 1 INVITE\r\nContact: <sip:{self.ext}@{loc}:{srv.port}>\r\n"
               f"Alert-Info: <sip:{loc}>;info=alert-autoanswer\r\nCall-Info: <sip:{loc}>;answer-after=0\r\n"
               f"Content-Type: application/sdp\r\nUser-Agent: cisco_voip\r\nContent-Length: {len(sdp)}\r\n\r\n{sdp}")
        leg["invite"] = msg.encode()
        srv.send(leg["invite"], dest)

    def leg_req(self, leg, method, cseq=None, to=None):
        srv = self.srv
        leg["cseq"] = cseq or leg["cseq"] + 1
        return (f"{method} {leg['ruri']} SIP/2.0\r\nVia: SIP/2.0/UDP {leg['local']}:{srv.port};rport;branch=z9hG4bK{secrets.token_hex(6)}\r\n"
                f"Max-Forwards: 70\r\nFrom: \"Annuncio\" <sip:{self.ext}@{leg['local']}>;tag={leg['ftag']}\r\nTo: {to or leg['to']}\r\n"
                f"Call-ID: {leg['cid']}\r\nCSeq: {leg['cseq']} {method}\r\nContent-Length: 0\r\n\r\n").encode()

    def drain(self):
        """Elabora le risposte dei telefoni chiamati."""
        srv = self.srv
        while True:
            try:
                r, a = self.q.get_nowait()
            except queue.Empty:
                return
            leg = self.legs.get(r.get("call-id", ""))
            if not leg:
                continue
            if r.is_req:
                if r.method == "BYE":
                    srv.send(make_reply(r, 200, "OK"), a)
                    leg["state"] = "done"
                    leg["media"] = None
                elif r.method == "OPTIONS":
                    srv.send(make_reply(r, 200, "OK"), a)
                continue
            if r.get("cseq", "").split()[-1:] != ["INVITE"]:
                continue
            st = r.status
            if st < 200:
                continue
            leg["to_full"] = r.get("to", leg["to"])
            cm = re.search(r"<([^>]+)>", r.get("contact", ""))
            if cm:
                leg["ruri"] = cm.group(1)
            if st >= 300:
                srv.send(self.leg_req(leg, "ACK", cseq=1, to=leg["to_full"]), leg["dest"])
                leg["state"] = "done"
                log.info("ANNUNCIO: %s non raggiungibile (%s)", leg["ext"], r.start)
                continue
            srv.send(self.leg_req(leg, "ACK", cseq=1, to=leg["to_full"]), leg["dest"])
            ab = sdp_audio(r.body.decode("utf-8", "replace")) if r.body else None
            if ab and leg["state"] != "talking":
                leg["media"] = (ab[0], ab[1])
                leg["state"] = "talking"
                self.joined = True
                log.info("ANNUNCIO: %s risponde", leg["ext"])

    def run(self):
        import select
        srv, m = self.srv, self.m
        self.sa = self.sb = None
        self.joined = False
        try:
            off = None
            if m.body and "sdp" in m.get("content-type", "").lower():
                off = sdp_audio(m.body.decode("utf-8", "replace"))
            pts = [x for x in (off[2] if off else []) if x in ("0", "8")]
            if not off or not pts:
                return srv.send(make_reply(m, 488, "Not Acceptable Here"), self.addr)
            self.phone_ip, self.phone_port, self.pt = off[0], off[1], int(pts[0])
            tg = self.targets()
            caller = parse_uri(m.get("from"))[0]
            if not tg:
                log.info("ANNUNCIO: %s ha chiamato ma non ci sono altri telefoni registrati", caller)
                return srv.send(make_reply(m, 480, "Temporarily Unavailable"), self.addr)
            self.sa, self.sb = bind_rtp_socket(), bind_rtp_socket()
            for x in (self.sa, self.sb):
                x.setblocking(False)
            srv.send(make_reply(m, 180, "Ringing"), self.addr)
            log.info("ANNUNCIO: %s parla a %d telefoni (%s)", caller, len(tg), ", ".join(tg))
            for e in tg:
                self.leg_invite(e)
            t0 = time.monotonic()
            while not self.joined and time.monotonic() - t0 < 6 and not self.stop_event.is_set():
                time.sleep(0.05)
                self.drain()
            if self.stop_event.is_set() or not self.joined:
                if not self.stop_event.is_set():
                    srv.send(make_reply(m, 480, "Temporarily Unavailable"), self.addr)
                return
            self.sdp_a = (f"v=0\r\no=cisco_voip 1 1 IN IP4 {self.local}\r\ns=Annuncio\r\nc=IN IP4 {self.local}\r\nt=0 0\r\n"
                          f"m=audio {self.sa.getsockname()[1]} RTP/AVP {self.pt}\r\n"
                          f"a=rtpmap:{self.pt} {'PCMA' if self.pt == 8 else 'PCMU'}/8000\r\na=ptime:20\r\na=sendrecv\r\n")
            self.answered = True
            srv.send(make_reply(m, 200, "OK", [f"Contact: <sip:{self.ext}@{self.local}:{srv.port}>",
                                               "Content-Type: application/sdp"], body=self.sdp_a), self.addr)
            self.relay(select)
        except Exception as e:  # noqa
            log.error("Annuncio: %s", e)
        finally:
            self.hangup_legs()
            if self.answered and not self.stop_event.is_set():
                self.send_bye()
            srv.services.pop(self.cid, None)
            for cid in self.legs:
                srv.outcalls.pop(cid, None)
            for x in (self.sa, self.sb):
                if x:
                    x.close()
            log.info("ANNUNCIO: terminato (%d s)", time.monotonic() - self.t_start)

    def hangup_legs(self):
        """Chiude la conversazione su tutti i telefoni: BYE (ripetuto fino a 3 volte) e CANCEL a chi non ha ancora risposto."""
        srv = self.srv
        for leg in self.legs.values():
            if leg["state"] == "calling":
                srv.send(self.leg_req(leg, "CANCEL", cseq=1), leg["dest"])
        for attempt in range(3):
            todo = [l for l in self.legs.values() if l["state"] == "talking"]
            if not todo:
                break
            for leg in todo:
                if attempt == 0:
                    leg["bye_cseq"] = leg["cseq"] + 1
                srv.send(self.leg_req(leg, "BYE", cseq=leg["bye_cseq"], to=leg.get("to_full")), leg["dest"])
            t0 = time.monotonic()
            while time.monotonic() - t0 < 1.0 and any(l["state"] == "talking" for l in todo):
                try:
                    r, a = self.q.get(timeout=0.1)
                except queue.Empty:
                    continue
                leg = self.legs.get(r.get("call-id", ""))
                if not leg:
                    continue
                if not r.is_req and r.get("cseq", "").split()[-1:] == ["BYE"] and r.status >= 200:
                    leg["state"] = "done"
                elif r.is_req and r.method == "BYE":
                    srv.send(make_reply(r, 200, "OK"), a)
                    leg["state"] = "done"
        for leg in self.legs.values():
            if leg["state"] == "talking":
                log.warning("ANNUNCIO: il telefono %s non ha confermato la chiusura", leg["ext"])

    def relay(self, select):
        seq, ts, ssrc, pt = random.randrange(65536), random.randrange(2 ** 32), random.randrange(2 ** 32), self.pt

        def out(payload):
            nonlocal seq, ts
            pkt = struct.pack("!BBHII", 0x80, pt, seq, ts, ssrc) + payload
            seq, ts = (seq + 1) & 0xFFFF, (ts + len(payload)) & 0xFFFFFFFF
            for leg in self.legs.values():
                if leg["state"] == "talking" and leg["media"]:
                    try:
                        self.sb.sendto(pkt, leg["media"])
                    except OSError:
                        pass

        chime = chime_samples() if CFG.get("page_all_chime", True) else []
        data = encode_pcm(chime, pt) if chime else b""
        pos, nxt = 0, time.monotonic()
        t_end = time.monotonic() + 600                          # un annuncio dura al massimo 10 minuti
        last_rx = time.monotonic()
        while not self.stop_event.is_set() and time.monotonic() < t_end:
            self.drain()
            if not any(l["state"] in ("talking", "calling") for l in self.legs.values()):
                return
            now = time.monotonic()
            if pos < len(data) and now >= nxt:                  # prima il jingle, a passo di 20 ms
                out(data[pos:pos + 160].ljust(160, bytes([0xD5 if pt == 8 else 0xFF])))
                pos += 160
                nxt += 0.02
                if now - nxt > 0.2:
                    nxt = now
            rd, _, _ = select.select([self.sa, self.sb], [], [], 0.01)
            for s in rd:
                try:
                    d, a = s.recvfrom(2048)
                except OSError:
                    continue
                if s is self.sa and a[0] == self.phone_ip:
                    last_rx = time.monotonic()
                    if pos >= len(data) and len(d) > 12:        # la voce passa solo a jingle finito
                        out(d[12:])
            if time.monotonic() - last_rx > 30:
                return


# --------------------------------------------------------------------------- segreteria telefonica
VM_DIR = BASE / "voicemail"


def vm_exts():
    """Interni che hanno la segreteria: tutti quelli configurati."""
    with CFG_LOCK:
        return {str(p.get("ext")) for p in CFG.get("phones", {}).values() if p.get("ext")}


def vm_dir(ext):
    d = VM_DIR / re.sub(r"\W", "_", str(ext))
    return d


def vm_files(ext, heard=False):
    d = vm_dir(ext) / ("ascoltati" if heard else "")
    return sorted(d.glob("*.wav")) if d.is_dir() else []


def vm_count(ext):
    try:
        return len(vm_files(ext))
    except OSError:
        return 0


def _ulaw_dec(b):
    b = ~b & 0xFF
    s = (((b & 15) << 3) + 0x84) << ((b >> 4) & 7)
    return -(s - 0x84) if b & 0x80 else s - 0x84


def _alaw_dec(b):
    b ^= 0x55
    e, man = (b >> 4) & 7, b & 15
    s = (man << 4) + 8 if e == 0 else ((man << 4) + 0x108) << (e - 1)
    return s if b & 0x80 else -s


_ULAW_T = [_ulaw_dec(i) for i in range(256)]
_ALAW_T = [_alaw_dec(i) for i in range(256)]


def g711_decode(data, pt):
    t = _ALAW_T if pt == 8 else _ULAW_T
    return [t[b] for b in data]


def vm_save(ext, caller, samples):
    d = vm_dir(ext)
    d.mkdir(parents=True, exist_ok=True)
    f = d / ("%s_%s.wav" % (time.strftime("%Y%m%d_%H%M%S"), re.sub(r"\W", "", str(caller)) or "sconosciuto"))
    with wave.open(str(f), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(struct.pack("<%dh" % len(samples), *[max(-32768, min(32767, v)) for v in samples]))
    return f


def vm_info(f):
    """(data e ora, mittente) dal nome del file."""
    mm = re.match(r"(\d{8})_(\d{6})_(.*)\.wav$", f.name)
    if not mm:
        return None, ""
    try:
        t = time.strptime(mm.group(1) + mm.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None, mm.group(3)
    return t, mm.group(3)


def vm_listen_audio(pt, ext):
    """Tutti i messaggi nuovi dell'interno, uno dopo l'altro, annunciati a voce (G.711 gia' codificato)."""
    files = vm_files(ext)
    if not files:
        return announcement_audio(pt, "Non ci sono nuovi messaggi.", False)
    out = announcement_audio(pt, "Hai %s %s." % (num_it(len(files)), "nuovo messaggio" if len(files) == 1 else "nuovi messaggi"), False)
    sil = bytes([0xD5 if pt == 8 else 0xFF]) * 4800
    for i, f in enumerate(files):
        t, frm = vm_info(f)
        intro = "Messaggio %s." % num_it(i + 1)
        if t:
            intro += " Ricevuto %s %s, alle ore %s%s." % (num_it(t.tm_mday), _MESI[t.tm_mon - 1], num_it(t.tm_hour),
                                                          (" e " + num_it(t.tm_min)) if t.tm_min else "")
        if frm.isdigit():
            intro += " Dall'interno %s." % say_digits(frm)
        out += announcement_audio(pt, intro, False)
        try:
            out += encode_pcm(load_pcm8k(f, 600), pt) + sil
        except Exception as e:  # noqa
            log.warning("SEGRETERIA: non riesco a leggere %s (%s)", f.name, e)
    return out + announcement_audio(pt, "Fine dei messaggi.", False)


def vm_mark_heard(ext):
    d = vm_dir(ext) / "ascoltati"
    d.mkdir(parents=True, exist_ok=True)
    for f in vm_files(ext):
        try:
            f.replace(d / f.name)
        except OSError:
            pass


class VoicemailCall(ServiceCall):
    """Risponde al posto dell'interno, dice il saluto, fa il bip e registra il messaggio."""

    def __init__(self, srv, m, addr, ext):
        super().__init__(srv, m, addr, "voicemail")
        self.target = ext
        self.caller = parse_uri(m.get("from"))[0]

    def send_bye(self):
        to = self.m.get("to", "")
        if "tag=" not in to:
            to += ";tag=" + reply_tag(self.m)
        msg = (f"BYE {self.contact_uri} SIP/2.0\r\nVia: SIP/2.0/UDP {self.local}:{self.srv.port};"
               f"branch=z9hG4bK{secrets.token_hex(6)}\r\nMax-Forwards: 70\r\n"
               f"From: {to}\r\nTo: {self.m.get('from', '')}\r\n"
               f"Call-ID: {self.cid}\r\nCSeq: 1 BYE\r\nContent-Length: 0\r\n\r\n")
        self.srv.send(msg.encode(), self.dest)

    def greeting(self, pt):
        g = str(CFG.get("voicemail_greeting") or "").strip()
        if not g:
            with CFG_LOCK:
                nm = next((p.get("name") for p in CFG["phones"].values() if str(p.get("ext")) == self.target), "")
            g = "Ha raggiunto la segreteria dell'interno %s%s. Lasciate un messaggio dopo il segnale." % (
                say_digits(self.target), (", " + nm) if nm else "")
        audio = announcement_audio(pt, g, False)
        beep = [int(9000 * math.sin(2 * math.pi * 1000 * i / 8000)) for i in range(3200)]
        return audio + encode_pcm([0] * 1600 + beep + [0] * 1600, pt)

    def pump(self, sock, st, dst):
        """Spedisce lo stream 'st' (saluto) e intanto tiene d'occhio l'arrivo dei pacchetti. Ritorna dst aggiornato."""
        nxt = time.monotonic()
        while not self.stop_event.is_set() and not st.finished:
            now = time.monotonic()
            if now >= nxt:
                pkt = st.next_packet()
                if pkt:
                    try:
                        sock.sendto(pkt, dst)
                    except OSError:
                        pass
                nxt += 0.02
                if now - nxt > 0.2:
                    nxt = now
                continue
            try:
                _, a = sock.recvfrom(2048)
                if a[0] == dst[0]:
                    dst = a
            except (BlockingIOError, OSError):
                time.sleep(min(0.004, max(0.0, nxt - now)))
        return dst

    def run(self):
        m, srv = self.m, self.srv
        sock = None
        try:
            offer = self.parse_offer()
            if not offer:
                srv.send(make_reply(m, 488, "Not Acceptable Here"), self.addr)
                return
            ip, port, pt = offer
            audio = self.greeting(pt)
            if self.cancelled or self.stop_event.is_set():
                srv.send(make_reply(m, 487, "Request Terminated"), self.addr)
                return
            sock = bind_rtp_socket()
            sock.setblocking(False)
            sdp = (f"v=0\r\no=cisco_voip 1 1 IN IP4 {self.local}\r\ns=Segreteria\r\nc=IN IP4 {self.local}\r\nt=0 0\r\n"
                   f"m=audio {sock.getsockname()[1]} RTP/AVP {pt}\r\n"
                   f"a=rtpmap:{pt} {'PCMA' if pt == 8 else 'PCMU'}/8000\r\na=ptime:20\r\na=sendrecv\r\n")
            self.answered = True
            srv.send(make_reply(m, 200, "OK", [f"Contact: <sip:{self.ext}@{self.local}:{srv.port}>",
                                               "Content-Type: application/sdp"], body=sdp), self.addr)
            dst = self.pump(sock, RtpStream(audio, pt, loop=False), (ip, port))
            if self.stop_event.is_set():
                return                                         # ha riattaccato durante il saluto
            log.info("SEGRETERIA: registro il messaggio di %s per l'interno %s", self.caller or "?", self.target)
            data, t0, last = bytearray(), time.monotonic(), time.monotonic()
            limit = max(10, int(CFG.get("voicemail_max", 90)))
            while not self.stop_event.is_set() and time.monotonic() - t0 < limit and time.monotonic() - last < 6:
                try:
                    pkt, a = sock.recvfrom(2048)
                    if a[0] == dst[0] and len(pkt) > 12 and (pkt[1] & 0x7F) in (0, 8):
                        data += pkt[12:]
                        last = time.monotonic()
                except (BlockingIOError, OSError):
                    time.sleep(0.005)
            samples = g711_decode(bytes(data), pt)
            if len(samples) < 8000:                            # meno di un secondo: nessun messaggio
                log.info("SEGRETERIA: messaggio troppo breve, scartato")
            else:
                f = vm_save(self.target, self.caller, samples)
                log.info("SEGRETERIA: messaggio salvato per l'interno %s da %s (%.0f s): %s", self.target,
                         self.caller or "?", len(samples) / 8000.0, f.name)
                srv.mwi_notify(self.target)
            if not self.stop_event.is_set():
                self.send_bye()
        except Exception as e:  # noqa
            log.error("Segreteria: %s", e)
        finally:
            srv.services.pop(self.cid, None)
            if sock:
                sock.close()


# --------------------------------------------------------------------------- linea esterna (account SIP di un provider)
def trunk_cfg():
    t = dict(DEFAULTS["trunk"])
    t.update(CFG.get("trunk") or {})
    t["server"] = str(t.get("server", "")).strip()
    t["user"] = str(t.get("user", "")).strip()
    t["realm"] = str(t.get("realm", "")).strip() or t["server"]
    t["auth_user"] = str(t.get("auth_user", "")).strip() or t["user"]
    t["prefix"] = str(t.get("prefix", "9")).strip() or "9"
    try:
        t["port"] = int(t.get("port") or 5060)
        t["expires"] = max(30, int(t.get("expires") or 120))
    except (TypeError, ValueError):
        t["port"], t["expires"] = 5060, 120
    t["ready"] = bool(t.get("enabled") and t["server"] and t["user"] and t.get("password"))
    return t


def digest_auth(header, method, uri, user, password):
    """Risposta a una sfida 'Digest' (401/407) del provider. Ritorna il valore dell'header Authorization."""
    ch = {k.lower(): (a or b) for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', header)}
    realm, nonce = ch.get("realm", ""), ch.get("nonce", "")
    h = lambda x: hashlib.md5(x.encode()).hexdigest()  # noqa: E731
    ha1, ha2 = h(f"{user}:{realm}:{password}"), h(f"{method}:{uri}")
    out = [f'username="{user}"', f'realm="{realm}"', f'nonce="{nonce}"', f'uri="{uri}"']
    if "auth" in ch.get("qop", "").replace(" ", "").split(","):
        cn, nc = secrets.token_hex(8), "00000001"
        resp = h(f"{ha1}:{nonce}:{nc}:{cn}:auth:{ha2}")
        out += [f'response="{resp}"', "algorithm=MD5", "qop=auth", f'cnonce="{cn}"', f"nc={nc}"]
    else:
        out += [f'response="{h(f"{ha1}:{nonce}:{ha2}")}"', "algorithm=MD5"]
    if ch.get("opaque"):
        out.append(f'opaque="{ch["opaque"]}"')
    return "Digest " + ", ".join(out)


def sdp_audio(text):
    """(ip, porta, [payload type]) del primo m=audio."""
    ip = port = None
    pts, sess_ip, sec = [], None, "s"
    for ln in text.replace("\r\n", "\n").split("\n"):
        if ln.startswith("m="):
            if ln.startswith("m=audio") and not pts:
                sec = "audio"
                p = ln.split(" ")
                try:
                    port = int(p[1])
                except (IndexError, ValueError):
                    return None
                pts = p[3:]
            else:
                sec = "other"
        elif ln.startswith("c=IN IP4 "):
            if sec == "s":
                sess_ip = ln.split()[2]
            elif sec == "audio":
                ip = ln.split()[2]
    ip = ip or sess_ip
    return (ip, port, pts) if ip and port else None


class TrunkClient(threading.Thread):
    """Si registra presso il provider (REGISTER con autenticazione) e tiene viva la registrazione."""

    def __init__(self, srv):
        super().__init__(daemon=True)
        self.srv = srv
        self.q = queue.Queue()
        self.registered = False
        self.status = "non configurata"
        self.ip = None
        self.ips = set()
        self.cid = ""
        self.cseq = 0
        self.sig = None
        self.stop_event = threading.Event()

    def is_trunk_addr(self, ip):
        return ip in self.ips

    def resolve(self, t):
        try:
            host, _, ips = socket.gethostbyname_ex(t["server"])
            self.ips = set(ips)
            self.ip = ips[0]
        except OSError as e:
            self.ip = None
            self.status = f"server {t['server']} non raggiungibile ({e})"
            return False
        return True

    def _register(self, t, expires):
        srv = self.srv
        local = local_ip_for(self.ip)
        srv.my_ips.add(local)
        realm, user = t["realm"], t["user"]
        if not self.cid:
            self.cid = secrets.token_hex(8) + "@" + local
            self.tag = secrets.token_hex(4)
        srv.outcalls[self.cid] = self
        uri = f"sip:{realm}"
        auth = None
        for attempt in range(2):
            self.cseq += 1
            L = [f"REGISTER {uri} SIP/2.0",
                 f"Via: SIP/2.0/UDP {local}:{srv.port};rport;branch=z9hG4bK{secrets.token_hex(6)}",
                 "Max-Forwards: 70", f"From: <sip:{user}@{realm}>;tag={self.tag}", f"To: <sip:{user}@{realm}>",
                 f"Call-ID: {self.cid}", f"CSeq: {self.cseq} REGISTER", f"Contact: <sip:{user}@{local}:{srv.port}>",
                 f"Expires: {expires}", "User-Agent: cisco_voip", "Allow: INVITE, ACK, CANCEL, BYE, OPTIONS"]
            if auth:
                L.append(auth)
            L.append("Content-Length: 0")
            while not self.q.empty():
                self.q.get_nowait()
            srv.send(("\r\n".join(L) + "\r\n\r\n").encode(), (self.ip, t["port"]))
            t_end = time.monotonic() + 8
            resp = None
            while time.monotonic() < t_end and not self.stop_event.is_set():
                try:
                    m, _ = self.q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if not m.is_req and m.status >= 200:
                    resp = m
                    break
            if resp is None:
                return False, "nessuna risposta dal server (controlla indirizzo e porta)"
            if resp.status == 200:
                return True, ""
            if resp.status in (401, 407) and attempt == 0:
                hdr = resp.get("www-authenticate") if resp.status == 401 else resp.get("proxy-authenticate")
                if not hdr or "digest" not in hdr.lower():
                    return False, "il server chiede un'autenticazione non supportata"
                val = digest_auth(hdr, "REGISTER", uri, t["auth_user"], t["password"])
                auth = ("Authorization: " if resp.status == 401 else "Proxy-Authorization: ") + val
                continue
            if resp.status in (401, 407, 403):
                return False, "utente o password non accettati"
            return False, resp.start
        return False, "autenticazione fallita"

    def run(self):
        retry = 30
        next_reg = 0.0
        while not self.stop_event.is_set() and self.srv.running:
            time.sleep(1)
            try:
                reload_cfg_if_changed()
            except Exception:  # noqa
                pass
            t = trunk_cfg()
            sig = (t["ready"], t["server"], t["port"], t["user"], t["auth_user"], t["password"], t["realm"], t["expires"])
            if sig != self.sig:                      # impostazioni cambiate: riparto da capo
                if self.registered and self.sig and self.sig[0] and self.ip:
                    try:
                        self._register(trunk_cfg_from_sig(self.sig, t), 0)
                    except Exception:  # noqa
                        pass
                self.sig, self.registered, next_reg = sig, False, 0.0
            if not t["ready"]:
                self.registered = False
                self.status = "disattivata" if not t["enabled"] else "mancano server, utente o password"
                continue
            if time.monotonic() < next_reg:
                continue
            if not self.resolve(t):
                log.warning("LINEA ESTERNA: %s", self.status)
                next_reg = time.monotonic() + retry
                continue
            ok, why = self._register(t, t["expires"])
            if ok:
                if not self.registered:
                    log.info("LINEA ESTERNA: registrata presso %s come %s", t["server"], t["user"])
                self.registered, self.status = True, f"registrata presso {t['server']}"
                next_reg = time.monotonic() + max(20, t["expires"] * 0.5)
                retry = 30
            else:
                if self.registered or self.status != "errore: " + why:
                    log.warning("LINEA ESTERNA: registrazione non riuscita: %s", why)
                self.registered, self.status = False, "errore: " + why
                next_reg = time.monotonic() + retry
                retry = min(300, retry * 2)
        if self.registered and self.ip:
            try:
                self._register(trunk_cfg(), 0)
            except Exception:  # noqa
                pass

    def stop(self):
        self.stop_event.set()


def trunk_cfg_from_sig(sig, t):
    d = dict(t)
    _, d["server"], d["port"], d["user"], d["auth_user"], d["password"], d["realm"], d["expires"] = sig
    return d


class TrunkOutCall(ServiceCall):
    """Chiamata verso l'esterno: il telefono compone 9 + numero, il server chiama il provider (con le credenziali
    dell'account) e collega l'audio dei due lati."""

    def __init__(self, srv, m, addr, number):
        super().__init__(srv, m, addr, "trunk")
        self.number = number
        self.q = queue.Queue()
        self.t = trunk_cfg()
        self.phone_bye = False
        self.t_start = time.monotonic()

    # ---- messaggi dal telefono (gestiti da SipServer.on_service)
    def phone_msg(self, m, addr):
        srv = self.srv
        if m.method == "BYE":
            srv.send(make_reply(m, 200, "OK"), addr)
            self.phone_bye = True
            self.stop_event.set()
        elif m.method == "CANCEL":
            srv.send(make_reply(m, 200, "OK"), addr)
            if not self.answered:
                self.cancelled = True
                self.stop_event.set()
        elif m.method == "INVITE":
            if "tag=" in m.get("to", "") and self.answered:     # re-INVITE (attesa / ripresa): rispondo io
                body = m.body.decode("utf-8", "replace") if m.body else ""
                d = "recvonly" if "a=sendonly" in body else "inactive" if "a=inactive" in body else "sendrecv"
                srv.send(make_reply(m, 200, "OK", [f"Contact: <sip:{self.number}@{self.local}:{srv.port}>",
                                                   "Content-Type: application/sdp"], body=self.sdp_a(d)), addr)
        elif m.method == "OPTIONS":
            srv.send(make_reply(m, 200, "OK"), addr)
        elif m.method != "ACK":
            srv.send(make_reply(m, 405, "Method Not Allowed"), addr)

    def sdp_a(self, direction="sendrecv"):
        pt = self.pt
        return (f"v=0\r\no=cisco_voip 1 2 IN IP4 {self.local}\r\ns=Linea esterna\r\nc=IN IP4 {self.local}\r\nt=0 0\r\n"
                f"m=audio {self.sa.getsockname()[1]} RTP/AVP {pt} 101\r\na=rtpmap:{pt} {'PCMA' if pt == 8 else 'PCMU'}/8000\r\n"
                f"a=rtpmap:101 telephone-event/8000\r\na=fmtp:101 0-16\r\na=ptime:20\r\na={direction}\r\n")

    def sdp_b(self):
        order = [x for x in ("8", "0") if x in self.offer_pts]
        rt = {"8": "PCMA", "0": "PCMU"}
        lines = "".join(f"a=rtpmap:{x} {rt[x]}/8000\r\n" for x in order)
        return (f"v=0\r\no=cisco_voip 1 1 IN IP4 {self.local_b}\r\ns=-\r\nc=IN IP4 {self.local_b}\r\nt=0 0\r\n"
                f"m=audio {self.sb.getsockname()[1]} RTP/AVP {' '.join(order)} 101\r\n{lines}"
                "a=rtpmap:101 telephone-event/8000\r\na=fmtp:101 0-16\r\na=ptime:20\r\na=sendrecv\r\n")

    # ---- messaggi verso il provider
    def _req(self, method, uri, to_hdr, cseq, extra=(), body="", new_branch=True):
        if new_branch:
            self.branch = "z9hG4bK" + secrets.token_hex(6)
        L = [f"{method} {uri} SIP/2.0", f"Via: SIP/2.0/UDP {self.local_b}:{self.srv.port};rport;branch={self.branch}",
             "Max-Forwards: 70", f"From: {self.from_b}", f"To: {to_hdr}", f"Call-ID: {self.cid_b}",
             f"CSeq: {cseq} {method}", "User-Agent: cisco_voip", *extra, f"Content-Length: {len(body.encode())}"]
        return ("\r\n".join(L) + "\r\n\r\n" + body).encode()

    def to_provider(self, data):
        self.srv.send(data, (self.t_ip, self.t["port"]))

    def fail_phone(self, code, reason):
        if not self.answered:
            self.srv.send(make_reply(self.m, code, reason), self.addr)

    def run(self):
        srv, t, m = self.srv, self.t, self.m
        self.sa = self.sb = None
        self.cid_b = secrets.token_hex(8) + "@trunk"
        try:
            tc = getattr(srv, "trunk", None)
            if not (t["ready"] and tc and tc.registered and tc.ip):
                log.warning("LINEA ESTERNA: chiamata a %s rifiutata: la linea esterna non e' registrata (%s)", self.number,
                            tc.status if tc else "non attiva")
                return self.fail_phone(480, "Temporarily Unavailable")
            self.t_ip = tc.ip
            off = None
            if m.body and "sdp" in m.get("content-type", "").lower():
                off = sdp_audio(m.body.decode("utf-8", "replace"))
            if not off or not {"0", "8"} & set(off[2]):
                log.warning("LINEA ESTERNA: il telefono non offre G.711, chiamata rifiutata")
                return self.fail_phone(488, "Not Acceptable Here")
            self.phone_ip, self.phone_port, self.offer_pts = off[0], off[1], [x for x in off[2] if x in ("0", "8")]
            self.local_b = local_ip_for(self.t_ip)
            srv.my_ips.add(self.local_b)
            self.sa, self.sb = bind_rtp_socket(), bind_rtp_socket()
            for x in (self.sa, self.sb):
                x.setblocking(False)
            self.pt = int(self.offer_pts[0])
            srv.outcalls[self.cid_b] = self
            srv.send(make_reply(m, 100, "Trying"), self.addr)
            caller = parse_uri(m.get("from"))[0]
            log.info("LINEA ESTERNA: %s chiama %s", caller, self.number)
            realm = t["realm"]
            ident = t["number"] or t["user"]
            self.from_b = f'"{ident}" <sip:{t["user"]}@{realm}>;tag={secrets.token_hex(4)}'
            to_b = f"<sip:{self.number}@{realm}>"
            ruri = f"sip:{self.number}@{realm}"
            contact = f"Contact: <sip:{t['user']}@{self.local_b}:{srv.port}>"
            cseq, auth = 1, None
            sent_at = time.monotonic()

            def send_invite():
                extra = [contact, "Content-Type: application/sdp", "Allow: INVITE, ACK, CANCEL, BYE, OPTIONS"]
                if auth:
                    extra.append(auth)
                self.to_provider(self._req("INVITE", ruri, to_b, cseq, extra, self.sdp_b()))

            send_invite()
            to_hdr, ans, early, cancel_sent = to_b, None, False, False
            while ans is None:
                if time.monotonic() - sent_at > 90:
                    self.to_provider(self._req("CANCEL", ruri, to_b, cseq, new_branch=False))
                    log.warning("LINEA ESTERNA: il provider non risponde")
                    return self.fail_phone(408, "Request Timeout")
                if self.stop_event.is_set() and not cancel_sent:       # il telefono ha riattaccato prima della risposta
                    cancel_sent = True
                    self.to_provider(self._req("CANCEL", ruri, to_b, cseq, new_branch=False))
                    sent_at = time.monotonic() - 80                     # aspetto al massimo ~10 s il 487
                try:
                    r, _ = self.q.get(timeout=0.3)
                except queue.Empty:
                    continue
                if r.is_req:
                    if r.method == "OPTIONS":
                        srv.send(make_reply(r, 200, "OK"), (self.t_ip, t["port"]))
                    continue
                if r.get("cseq", "").split()[-1:] != ["INVITE"]:
                    continue
                st = r.status
                if st == 100:
                    continue
                if st < 200:
                    if r.body and "sdp" in r.get("content-type", "").lower() and not early:
                        a = sdp_audio(r.body.decode("utf-8", "replace"))
                        if a:
                            early = True
                            self.eb = (a[0], a[1])
                            self.pb_ip = a[0]
                            if not self.cancelled:
                                srv.send(make_reply(m, 183, "Session Progress", [f"Contact: <sip:{self.number}@{self.local}:{srv.port}>",
                                                                                  "Content-Type: application/sdp"], body=self.sdp_a()), self.addr)
                                self.answered_early = True
                    elif st in (180, 183) and not early:
                        srv.send(make_reply(m, 180, "Ringing"), self.addr)
                    continue
                to_hdr = r.get("to", to_b)
                if st >= 300:
                    self.to_provider(self._req("ACK", ruri, to_hdr, cseq, new_branch=False))
                    if st in (401, 407) and auth is None and not self.stop_event.is_set():
                        h = r.get("www-authenticate") if st == 401 else r.get("proxy-authenticate")
                        if h and "digest" in h.lower():
                            val = digest_auth(h, "INVITE", ruri, t["auth_user"], t["password"])
                            auth = ("Authorization: " if st == 401 else "Proxy-Authorization: ") + val
                            cseq += 1
                            send_invite()
                            continue
                    if st in (401, 407):
                        log.warning("LINEA ESTERNA: il provider rifiuta le credenziali per le chiamate (%s)", r.start)
                        return self.fail_phone(403, "Forbidden")
                    log.info("LINEA ESTERNA: chiamata a %s non riuscita: %s", self.number, r.start)
                    parts = r.start.split(" ", 2)
                    return self.fail_phone(487 if self.stop_event.is_set() else st, parts[2] if len(parts) > 2 else "Error")
                ans = r
            # ---- risposta
            self.to_hdr_b, self.cseq_b = to_hdr, cseq
            cm = re.search(r"<([^>]+)>", ans.get("contact", ""))
            self.ruri_b = cm.group(1) if cm else ruri
            self.to_provider(self._req("ACK", self.ruri_b, to_hdr, cseq))
            ab = sdp_audio(ans.body.decode("utf-8", "replace")) if ans.body else None
            if not ab or not {"0", "8"} & set(ab[2]):
                log.warning("LINEA ESTERNA: il provider ha risposto senza audio G.711")
                self.to_provider(self._req("BYE", self.ruri_b, to_hdr, cseq + 1))
                return self.fail_phone(488, "Not Acceptable Here")
            self.eb = (ab[0], ab[1])
            self.pb_ip = ab[0]
            self.pt = int(next(x for x in ab[2] if x in ("0", "8")))
            if self.stop_event.is_set():                              # il telefono ha riattaccato proprio ora
                self.to_provider(self._req("BYE", self.ruri_b, to_hdr, cseq + 1))
                return self.fail_phone(487, "Request Terminated")
            self.answered = True
            srv.send(make_reply(m, 200, "OK", [f"Contact: <sip:{self.number}@{self.local}:{srv.port}>",
                                               "Content-Type: application/sdp"], body=self.sdp_a()), self.addr)
            log.info("LINEA ESTERNA: %s risponde, audio %s", self.number, "PCMA" if self.pt == 8 else "PCMU")
            self.bridge()
        except Exception as e:  # noqa
            log.error("Linea esterna: %s", e)
            try:
                self.fail_phone(500, "Server Error")
            except Exception:  # noqa
                pass
        finally:
            srv.services.pop(self.cid, None)
            srv.outcalls.pop(self.cid_b, None)
            for x in (self.sa, self.sb):
                if x:
                    x.close()
            log.info("LINEA ESTERNA: chiamata a %s terminata (%d s)", self.number, time.monotonic() - self.t_start)

    def bridge(self):
        """Gira l'audio tra telefono e provider e ascolta la segnalazione finche' uno dei due riattacca."""
        import select
        srv, ea = self.srv, (self.phone_ip, self.phone_port)
        eb, last_rx = self.eb, time.monotonic()
        silence = bytes([0xD5 if self.pt == 8 else 0xFF]) * 160
        hdr = b"\x80" + bytes([self.pt]) + b"\0\0" + b"\0\0\0\0" + b"\0\0\0\1"
        t_end = time.monotonic() + 4 * 3600
        n = 0
        first_b = True
        while not self.stop_event.is_set() and time.monotonic() < t_end:
            rd, _, _ = select.select([self.sa, self.sb], [], [], 0.02)
            for s in rd:
                try:
                    data, a = s.recvfrom(2048)
                except OSError:
                    continue
                last_rx = time.monotonic()
                if s is self.sa:
                    if a[0] == self.phone_ip:
                        ea = a
                        if eb:
                            self.sb.sendto(data, eb)
                else:
                    if first_b or a[0] == eb[0] or a[0] in srv.trunk.ips:
                        if a != eb:
                            eb = a                               # NAT: il provider invia da un altro indirizzo/porta
                        first_b = False
                        self.sa.sendto(data, ea)
            n += 1
            if n % 50 == 0 and eb:                               # ~1 s: apre il NAT con un pacchetto di silenzio finche' non arriva audio
                if time.monotonic() - last_rx > 1.0:
                    seq = (n // 50) & 0xFFFF
                    self.sb.sendto(hdr[:2] + seq.to_bytes(2, "big") + hdr[4:] + silence, eb)
            while True:
                try:
                    r, a = self.q.get_nowait()
                except queue.Empty:
                    break
                if r.is_req:
                    if r.method == "BYE":
                        srv.send(make_reply(r, 200, "OK"), (self.t_ip, self.t["port"]))
                        log.info("LINEA ESTERNA: %s ha riattaccato", self.number)
                        self.send_bye()
                        return
                    if r.method == "INVITE":                     # re-INVITE del provider: mantengo il flusso
                        srv.send(make_reply(r, 200, "OK", [f"Contact: <sip:{self.t['user']}@{self.local_b}:{srv.port}>",
                                                           "Content-Type: application/sdp"], body=self.sdp_b()), (self.t_ip, self.t["port"]))
                    elif r.method == "OPTIONS":
                        srv.send(make_reply(r, 200, "OK"), (self.t_ip, self.t["port"]))
                elif r.get("cseq", "").split()[-1:] == ["INVITE"] and 200 <= r.status < 300:
                    self.to_provider(self._req("ACK", self.ruri_b, self.to_hdr_b, self.cseq_b, new_branch=False))
        if self.stop_event.is_set():                             # ha riattaccato il telefono: BYE al provider
            self.cseq_b += 1
            self.to_provider(self._req("BYE", self.ruri_b, self.to_hdr_b, self.cseq_b))
            t_end = time.monotonic() + 3
            while time.monotonic() < t_end:
                try:
                    r, a = self.q.get(timeout=0.3)
                except queue.Empty:
                    continue
                if not r.is_req and r.get("cseq", "").split()[-1:] == ["BYE"]:
                    if r.status in (401, 407):
                        h = r.get("www-authenticate") if r.status == 401 else r.get("proxy-authenticate")
                        if h and "digest" in h.lower():
                            val = digest_auth(h, "BYE", self.ruri_b, self.t["auth_user"], self.t["password"])
                            self.cseq_b += 1
                            self.to_provider(self._req("BYE", self.ruri_b, self.to_hdr_b, self.cseq_b,
                                                       [("Authorization: " if r.status == 401 else "Proxy-Authorization: ") + val]))
                            continue
                    break
            log.info("LINEA ESTERNA: il telefono ha riattaccato")


# --------------------------------------------------------------------------- telefono nel programma (softphone)
class AudioIO:
    """Microfono e altoparlanti del PC (libreria sounddevice). Lavora a blocchi da 20 ms a 8 kHz; se la scheda audio
    non accetta 8 kHz apre un'altra frequenza e converte."""

    def __init__(self, in_dev=None, out_dev=None):
        self.in_dev, self.out_dev = in_dev or None, out_dev or None
        self.cap = queue.Queue(maxsize=25)         # microfono -> rete (blocchi da 160 campioni int16)
        self.play = []                              # rete -> altoparlanti
        self.play_lock = threading.Lock()
        self.muted = False
        self.streams = []
        self.rate = 8000
        self.err = ""

    @staticmethod
    def devices():
        """([ingressi], [uscite]) come elenchi di nomi."""
        try:
            import sounddevice as sd
            ins, outs = [], []
            for d in sd.query_devices():
                if d["max_input_channels"] > 0 and d["name"] not in ins:
                    ins.append(d["name"])
                if d["max_output_channels"] > 0 and d["name"] not in outs:
                    outs.append(d["name"])
            return ins, outs
        except Exception:  # noqa
            return [], []

    def start(self):
        try:
            import numpy as np
            import sounddevice as sd
        except ImportError:
            self.err = "manca la libreria audio: da PowerShell scrivi  pip install sounddevice numpy"
            return False
        except OSError as e:
            self.err = f"libreria audio non utilizzabile ({e})"
            return False
        self.np = np
        last = ""
        for rate in (8000, 16000, 48000, 44100):
            blk = rate // 50
            try:
                def cb_in(indata, frames, t, status, rate=rate):
                    a = indata[:, 0].astype(np.float32)
                    if rate != 8000:
                        a = np.interp(np.linspace(0, len(a) - 1, 160), np.arange(len(a)), a)
                    b = (np.zeros(160, dtype=np.int16) if self.muted else np.clip(a, -32768, 32767).astype(np.int16))
                    try:
                        self.cap.put_nowait(b.tobytes())
                    except queue.Full:
                        pass

                def cb_out(outdata, frames, t, status, rate=rate):
                    with self.play_lock:
                        b = self.play.pop(0) if self.play else None
                    if b is None:
                        outdata[:] = 0
                        return
                    a = np.frombuffer(b, dtype=np.int16).astype(np.float32)
                    if rate != 8000:
                        a = np.interp(np.linspace(0, len(a) - 1, frames), np.arange(len(a)), a)
                    outdata[:, 0] = a.astype(np.int16)[:frames]

                si = sd.InputStream(samplerate=rate, channels=1, dtype="int16", blocksize=blk, device=self.in_dev, callback=cb_in)
                so = sd.OutputStream(samplerate=rate, channels=1, dtype="int16", blocksize=blk, device=self.out_dev, callback=cb_out)
                si.start()
                so.start()
                self.streams = [si, so]
                self.rate = rate
                return True
            except Exception as e:  # noqa
                last = str(e)
                for s in self.streams:
                    try:
                        s.close()
                    except Exception:  # noqa
                        pass
                self.streams = []
        self.err = f"scheda audio non utilizzabile: {last}"
        return False

    def put_play(self, samples_bytes):
        with self.play_lock:
            self.play.append(samples_bytes)
            if len(self.play) > 12:                    # al massimo ~240 ms in coda: meglio saltare che accumulare ritardo
                del self.play[:len(self.play) - 6]

    def stop(self):
        for s in self.streams:
            try:
                s.stop()
                s.close()
            except Exception:  # noqa
                pass
        self.streams = []


class SoftPhone:
    """Telefono SIP dentro il programma: si registra al server come un interno, chiama, riceve, risponde,
    mette in attesa e manda i toni DTMF. L'audio e' G.711."""

    def __init__(self, ext, password="", server_ip=None, server_port=5060, audio_factory=None):
        self.ext, self.password = str(ext), password
        self.server = (server_ip or SERVER_IP, int(server_port))
        self.audio_factory = audio_factory or AudioIO
        self.audio = None
        self.events = queue.Queue()                 # (tipo, testo) per la finestra
        self.state = "idle"                         # idle | calling | ringing | incoming | active
        self.peer = ""
        self.registered = False
        self.status = "avvio..."
        self.running = False
        self.held = False
        self.muted = False
        self.t_answer = None
        self.lock = threading.RLock()
        self.sock = None
        self.rtp = None
        self.dtmf_q = queue.Queue()
        self.call = None
        self.in_dev = self.out_dev = None

    # ---------------------------------------------------------------- avvio / arresto
    def start(self):
        self.local = local_ip_for(self.server[0])
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for port in [5062] + list(range(5064, 5080)) + [0]:
            try:
                self.sock.bind((self.local, port))
                break
            except OSError:
                continue
        self.sport = self.sock.getsockname()[1]
        self.sock.settimeout(0.5)
        self.running = True
        self.reg_cid = secrets.token_hex(8) + "@" + self.local
        self.reg_tag = secrets.token_hex(4)
        self.reg_cseq = 0
        self.reg_auth = None
        self.reg_next = 0.0
        threading.Thread(target=self._rx, daemon=True, name="softphone-rx").start()
        threading.Thread(target=self._reg_loop, daemon=True, name="softphone-reg").start()

    def stop(self):
        self.hangup()
        if self.running and self.registered:
            try:
                self._register(0)
                time.sleep(0.3)
            except Exception:  # noqa
                pass
        self.running = False
        try:
            self.sock.close()
        except Exception:  # noqa
            pass

    def ev(self, kind, text=""):
        self.events.put((kind, text))

    def _send(self, data, addr=None):
        try:
            self.sock.sendto(data, addr or self.server)
        except OSError:
            pass

    # ---------------------------------------------------------------- registrazione
    def _register(self, expires=300):
        self.reg_cseq += 1
        u = f"sip:{self.server[0]}"
        L = [f"REGISTER {u} SIP/2.0",
             f"Via: SIP/2.0/UDP {self.local}:{self.sport};rport;branch=z9hG4bK{secrets.token_hex(6)}",
             "Max-Forwards: 70", f"From: <sip:{self.ext}@{self.server[0]}>;tag={self.reg_tag}",
             f"To: <sip:{self.ext}@{self.server[0]}>", f"Call-ID: {self.reg_cid}", f"CSeq: {self.reg_cseq} REGISTER",
             f"Contact: <sip:{self.ext}@{self.local}:{self.sport}>", f"Expires: {expires}",
             "User-Agent: cisco_voip softphone", "Allow: INVITE, ACK, CANCEL, BYE, OPTIONS, NOTIFY"]
        if self.reg_auth:
            L.append(self.reg_auth)
        L.append("Content-Length: 0")
        self._send(("\r\n".join(L) + "\r\n\r\n").encode())

    def _reg_loop(self):
        while self.running:
            if time.monotonic() >= self.reg_next:
                self._register(300)
                # senza risposta entro 5 s il server non c'e': riprovo spesso finche' non risponde
                self.reg_next = time.monotonic() + (100 if self.registered else 8)
                self.reg_sent = time.monotonic()
            elif self.registered is False and time.monotonic() - getattr(self, "reg_sent", 0) > 5:
                self.status = "nessuna risposta dal server (avvialo con 'Avvia server')"
            time.sleep(0.5)

    def _on_register_response(self, m):
        if m.status == 200:
            if not self.registered:
                log.info("Telefono del programma registrato come interno %s", self.ext)
            self.registered, self.status = True, f"registrato come interno {self.ext}"
        elif m.status in (401, 407) and not self.reg_auth:
            h = m.get("www-authenticate") if m.status == 401 else m.get("proxy-authenticate")
            if h and "digest" in h.lower():
                self.reg_auth = ("Authorization: " if m.status == 401 else "Proxy-Authorization: ") + \
                    digest_auth(h, "REGISTER", f"sip:{self.server[0]}", self.ext, self.password)
                self._register(300)
        elif m.status >= 300:
            self.registered, self.status = False, f"registrazione rifiutata: {m.start}"

    # ---------------------------------------------------------------- ricezione
    def _rx(self):
        while self.running:
            try:
                data, addr = self.sock.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                m = Msg(data)
            except Exception:  # noqa
                continue
            try:
                with self.lock:
                    self._handle(m, addr)
            except Exception as e:  # noqa
                log.error("Telefono del programma: %s", e)

    def _handle(self, m, addr):
        if not m.is_req:
            if m.get("call-id") == self.reg_cid:
                return self._on_register_response(m)
            return self._on_call_response(m)
        meth = m.method
        if meth == "INVITE":
            return self._on_invite(m, addr)
        c = self.call
        same = c and m.get("call-id") == c["cid"]
        if meth in ("OPTIONS", "NOTIFY", "MESSAGE", "INFO", "UPDATE") and not (meth == "UPDATE" and same):
            return self._send(make_reply(m, 200, "OK", ["Allow: INVITE, ACK, CANCEL, BYE, OPTIONS, NOTIFY"]), addr)
        if not same:
            if meth != "ACK":
                self._send(make_reply(m, 481, "Call/Transaction Does Not Exist"), addr)
            return
        if meth == "ACK":
            return
        if meth == "BYE":
            self._send(make_reply(m, 200, "OK"), addr)
            self._end_call("chiamata terminata dall'altro interno")
        elif meth == "CANCEL":
            self._send(make_reply(m, 200, "OK"), addr)
            if self.state == "incoming":
                self._send(make_reply(c["inv"], 487, "Request Terminated"), c["reply_addr"])
                self._end_call("chiamata persa da " + self.peer)

    # ---------------------------------------------------------------- chiamata in uscita
    def call_to(self, number):
        number = re.sub(r"[^0-9*#+]", "", str(number))
        with self.lock:
            if self.state != "idle" or not number:
                return False
            if not self.registered:
                self.ev("info", "Il telefono non e' registrato: avvia il server")
                return False
            if not self._open_audio():
                return False
            self.rtp_sock = bind_rtp_socket()
            cid = secrets.token_hex(8) + "@" + self.local
            self.call = {"dir": "out", "cid": cid, "from_tag": secrets.token_hex(4), "cseq": 1, "number": number,
                         "auth": None, "t0": time.monotonic(), "to": f"<sip:{number}@{self.server[0]}>", "remote_tag": None}
            self.peer, self.state, self.held, self.t_answer = number, "calling", False, None
            self._send_invite()
            self.ev("state", f"Chiamo {number}...")
            threading.Thread(target=self._call_timeout, args=(cid,), daemon=True).start()
            return True

    def _sdp(self, direction="sendrecv"):
        port = self.rtp_sock.getsockname()[1]
        pts = [self.call["pt"]] if self.call and self.call.get("pt") is not None else [8, 0]
        rt = {8: "PCMA", 0: "PCMU"}
        return ("v=0\r\no=cisco_voip 1 1 IN IP4 %s\r\ns=-\r\nc=IN IP4 %s\r\nt=0 0\r\nm=audio %d RTP/AVP %s 101\r\n%s"
                "a=rtpmap:101 telephone-event/8000\r\na=fmtp:101 0-16\r\na=ptime:20\r\na=%s\r\n") % (
            self.local, self.local, port, " ".join(str(p) for p in pts),
            "".join(f"a=rtpmap:{p} {rt[p]}/8000\r\n" for p in pts), direction)

    def _send_invite(self, direction="sendrecv", reinvite=False):
        c = self.call
        body = self._sdp(direction)
        target = c["remote_uri"] if reinvite else f"sip:{c['number']}@{self.server[0]}"
        to = c["to_full"] if reinvite else c["to"]
        c["branch"] = "z9hG4bK" + secrets.token_hex(6)
        L = [f"INVITE {target} SIP/2.0", f"Via: SIP/2.0/UDP {self.local}:{self.sport};rport;branch={c['branch']}",
             "Max-Forwards: 70", f"From: \"{self.ext}\" <sip:{self.ext}@{self.server[0]}>;tag={c['from_tag']}", f"To: {to}",
             f"Call-ID: {c['cid']}", f"CSeq: {c['cseq']} INVITE", f"Contact: <sip:{self.ext}@{self.local}:{self.sport}>",
             "Content-Type: application/sdp", "Allow: INVITE, ACK, CANCEL, BYE, OPTIONS, NOTIFY", "User-Agent: cisco_voip softphone"]
        if c.get("auth") and not reinvite:
            L.append(c["auth"])
        L.append(f"Content-Length: {len(body.encode())}")
        self._send(("\r\n".join(L) + "\r\n\r\n" + body).encode())

    def _call_timeout(self, cid):
        time.sleep(60)
        with self.lock:
            if self.call and self.call["cid"] == cid and self.state in ("calling", "ringing"):
                self.hangup()

    def _on_call_response(self, m):
        c = self.call
        if not c or m.get("call-id") != c["cid"]:
            return
        meth = (m.get("cseq", "").split() or ["", ""])[-1]
        st = m.status
        if meth == "INVITE":
            if st == 100:
                return
            if st < 200:
                if self.state == "calling":
                    self.state = "ringing"
                    self.ev("state", f"Squilla {self.peer}...")
                return
            if 200 <= st < 300:
                tag = re.search(r"tag=([^;>\s]+)", m.get("to", ""))
                c["remote_tag"] = tag.group(1) if tag else None
                c["to_full"] = m.get("to", c["to"])
                cm = re.search(r"<([^>]+)>", m.get("contact", ""))
                c["remote_uri"] = cm.group(1) if cm else f"sip:{c['number']}@{self.server[0]}"
                self._send(self._in_dialog("ACK", c["cseq"]))
                sd = sdp_audio(m.body.decode("utf-8", "replace")) if m.body else None
                if self.state == "active":                 # risposta a un re-INVITE (attesa / ripresa)
                    return
                if not sd or not {"0", "8"} & set(sd[2]):
                    self._send(self._in_dialog("BYE", c["cseq"] + 1))
                    return self._end_call("l'altro lato non ha audio G.711")
                c["pt"] = int(next(x for x in sd[2] if x in ("0", "8")))
                self._start_media((sd[0], sd[1]))
                self.state, self.t_answer = "active", time.monotonic()
                self.ev("state", f"In chiamata con {self.peer}")
                return
            if st in (401, 407) and not c.get("auth"):
                h = m.get("www-authenticate") if st == 401 else m.get("proxy-authenticate")
                if h and "digest" in h.lower():
                    c["auth"] = ("Authorization: " if st == 401 else "Proxy-Authorization: ") + \
                        digest_auth(h, "INVITE", f"sip:{c['number']}@{self.server[0]}", self.ext, self.password)
                    c["cseq"] += 1
                    return self._send_invite()
            reasons = {404: "numero non trovato o interno non registrato", 480: "non raggiungibile", 486: "occupato",
                       487: "chiamata annullata", 488: "audio non compatibile", 603: "rifiutata"}
            return self._end_call(reasons.get(st, m.start))
        if meth == "BYE":
            return self._end_call("")

    def _in_dialog(self, method, cseq, extra=(), body=""):
        c = self.call
        if c["dir"] == "out":
            frm = f"\"{self.ext}\" <sip:{self.ext}@{self.server[0]}>;tag={c['from_tag']}"
            to = c.get("to_full", c["to"])
            uri = c.get("remote_uri", f"sip:{c['number']}@{self.server[0]}")
        else:
            frm, to, uri = c["my_from"], c["their_from"], c["remote_uri"]
        L = [f"{method} {uri} SIP/2.0", f"Via: SIP/2.0/UDP {self.local}:{self.sport};rport;branch=z9hG4bK{secrets.token_hex(6)}",
             "Max-Forwards: 70", f"From: {frm}", f"To: {to}", f"Call-ID: {c['cid']}", f"CSeq: {cseq} {method}",
             f"Contact: <sip:{self.ext}@{self.local}:{self.sport}>", "User-Agent: cisco_voip softphone", *extra,
             f"Content-Length: {len(body.encode())}"]
        return ("\r\n".join(L) + "\r\n\r\n" + body).encode()

    # ---------------------------------------------------------------- chiamata in arrivo
    def _on_invite(self, m, addr):
        c = self.call
        if c and m.get("call-id") == c["cid"] and "tag=" in m.get("to", ""):     # re-INVITE: attesa/ripresa dall'altro lato
            body = m.body.decode("utf-8", "replace") if m.body else ""
            d = "recvonly" if "a=sendonly" in body else "inactive" if "a=inactive" in body else "sendrecv"
            sd = sdp_audio(body) if body else None
            if sd and self.state == "active":
                self._start_media((sd[0], sd[1]), restart=False)
            return self._send(make_reply(m, 200, "OK", [f"Contact: <sip:{self.ext}@{self.local}:{self.sport}>",
                                                        "Content-Type: application/sdp"], body=self._sdp(d)), addr)
        if self.state != "idle":
            return self._send(make_reply(m, 486, "Busy Here"), addr)
        sd = sdp_audio(m.body.decode("utf-8", "replace")) if m.body else None
        if not sd or not {"0", "8"} & set(sd[2]):
            return self._send(make_reply(m, 488, "Not Acceptable Here"), addr)
        frm = parse_uri(m.get("from"))[0] or "sconosciuto"
        cm = re.search(r"<([^>]+)>", m.get("contact", ""))
        tag = reply_tag(m)
        self.call = {"dir": "in", "cid": m.get("call-id"), "inv": m, "pt": int(next(x for x in sd[2] if x in ("8", "0"))),
                     "offer": (sd[0], sd[1]), "cseq": 1, "to_tag": tag,
                     "their_from": m.get("from", ""), "my_from": m.get("to", "") + (";tag=" + tag if "tag=" not in m.get("to", "") else ""),
                     "remote_uri": cm.group(1) if cm else f"sip:{frm}@{self.server[0]}", "reply_addr": addr}
        self.peer, self.state, self.held, self.t_answer = frm, "incoming", False, None
        self._send(make_reply(m, 180, "Ringing", [f"Contact: <sip:{self.ext}@{self.local}:{self.sport}>"]), addr)
        self.ev("incoming", frm)

    def answer(self):
        with self.lock:
            c = self.call
            if self.state != "incoming" or not c:
                return False
            if not self._open_audio():
                self._send(make_reply(c["inv"], 480, "Temporarily Unavailable"), c["reply_addr"])
                self._end_call("audio non disponibile")
                return False
            self.rtp_sock = bind_rtp_socket()
            self._send(make_reply(c["inv"], 200, "OK", [f"Contact: <sip:{self.ext}@{self.local}:{self.sport}>",
                                                        "Content-Type: application/sdp"], body=self._sdp()), c["reply_addr"])
            self._start_media(c["offer"])
            self.state, self.t_answer = "active", time.monotonic()
            self.ev("state", f"In chiamata con {self.peer}")
            return True

    def reject(self):
        with self.lock:
            c = self.call
            if self.state == "incoming" and c:
                self._send(make_reply(c["inv"], 603, "Decline"), c["reply_addr"])
                self._end_call("chiamata rifiutata")

    # ---------------------------------------------------------------- fine chiamata, attesa, DTMF, muto
    def hangup(self):
        with self.lock:
            c = self.call
            if not c:
                return
            if self.state in ("calling", "ringing") and c["dir"] == "out":
                L = [f"CANCEL sip:{c['number']}@{self.server[0]} SIP/2.0",
                     f"Via: SIP/2.0/UDP {self.local}:{self.sport};rport;branch={c.get('branch', 'z9hG4bK0')}", "Max-Forwards: 70",
                     f"From: \"{self.ext}\" <sip:{self.ext}@{self.server[0]}>;tag={c['from_tag']}", f"To: {c['to']}",
                     f"Call-ID: {c['cid']}", f"CSeq: {c['cseq']} CANCEL", "Content-Length: 0"]
                self._send(("\r\n".join(L) + "\r\n\r\n").encode())
                return self._end_call("chiamata annullata")
            if self.state == "incoming":
                return self.reject()
            if self.state == "active":
                c["cseq"] += 1
                self._send(self._in_dialog("BYE", c["cseq"]))
            self._end_call("chiamata terminata")

    def set_hold(self, hold):
        with self.lock:
            c = self.call
            if self.state != "active" or not c or hold == self.held:
                return
            self.held = hold
            c["cseq"] += 1
            body = self._sdp("sendonly" if hold else "sendrecv")
            self._send(self._in_dialog("INVITE", c["cseq"], ["Content-Type: application/sdp"], body))
            self.ev("state", ("In attesa: " if hold else "In chiamata con ") + self.peer)

    def set_mute(self, mute):
        self.muted = bool(mute)
        if self.audio:
            self.audio.muted = self.muted

    def send_dtmf(self, digit):
        if self.state == "active" and digit in "0123456789*#ABCD":
            self.dtmf_q.put(digit)

    def _end_call(self, why):
        peer = self.peer
        self._stop_media()
        self.call, self.state, self.held, self.t_answer = None, "idle", False, None
        self.peer = ""
        self.ev("ended", why)
        return peer

    # ---------------------------------------------------------------- audio (RTP)
    def _open_audio(self):
        if self.audio is None:
            self.audio = self.audio_factory(self.in_dev, self.out_dev)
            if not self.audio.start():
                err = self.audio.err
                self.audio = None
                self.ev("info", err)
                return False
        self.audio.muted = self.muted
        return True

    def _start_media(self, remote, restart=True):
        self.remote_rtp = remote
        if getattr(self, "_media_on", False):
            return
        self._media_on = True
        threading.Thread(target=self._rtp_loop, daemon=True, name="softphone-rtp").start()

    def _stop_media(self):
        self._media_on = False
        time.sleep(0.05)
        s = getattr(self, "rtp_sock", None)
        if s:
            try:
                s.close()
            except OSError:
                pass
            self.rtp_sock = None
        if self.audio:
            self.audio.stop()
            self.audio = None

    def _rtp_loop(self):
        sock, aud, pt = self.rtp_sock, self.audio, self.call["pt"]
        seq, ts, ssrc = random.randrange(65536), random.randrange(2 ** 32), random.randrange(2 ** 32)
        nxt = time.monotonic()
        silence = bytes([0xD5 if pt == 8 else 0xFF]) * 160
        dt = []          # pacchetti DTMF ancora da mandare
        marker = False
        while self._media_on and self.running:
            now = time.monotonic()
            # ricezione
            try:
                import select as _sel
                while _sel.select([sock], [], [], 0)[0]:
                    data, a = sock.recvfrom(2048)
                    if len(data) > 12 and (data[0] >> 6) == 2:
                        p = data[1] & 0x7F
                        off = 12 + 4 * (data[0] & 0x0F)
                        if data[0] & 0x10 and len(data) > off + 4:
                            off += 4 + 4 * int.from_bytes(data[off + 2:off + 4], "big")
                        if p in (0, 8):
                            self.remote_rtp = a if a[0] == self.remote_rtp[0] else self.remote_rtp
                            pcm = struct.pack("<%dh" % (len(data) - off), *g711_decode(data[off:], p))
                            if len(pcm) == 320:
                                aud.put_play(pcm)
            except (OSError, ValueError):
                break
            # invio ogni 20 ms
            if now >= nxt:
                nxt += 0.02
                if now - nxt > 0.2:
                    nxt = now + 0.02
                try:
                    while not self.dtmf_q.empty() and not dt:
                        d = self.dtmf_q.get_nowait()
                        ev = "0123456789*#ABCD".index(d)
                        dt = [(ev, 0, 160 * (i + 1)) for i in range(6)] + [(ev, 1, 960)] * 3
                        dt_ts, marker = ts, True
                    if dt:
                        ev, end, dur = dt.pop(0)
                        pkt = bytearray(b"\x80" + bytes([(0x80 if marker else 0) | 101]) + seq.to_bytes(2, "big") +
                                        dt_ts.to_bytes(4, "big") + ssrc.to_bytes(4, "big"))
                        pkt += bytes([ev, (0x80 if end else 0) | 10]) + dur.to_bytes(2, "big")
                        marker = False
                        if not dt:
                            ts += 960
                    else:
                        try:
                            pcm = aud.cap.get_nowait()
                        except queue.Empty:
                            pcm = None
                        payload = encode_pcm(struct.unpack("<160h", pcm), pt) if pcm else silence
                        pkt = bytearray(b"\x80" + bytes([pt]) + seq.to_bytes(2, "big") + ts.to_bytes(4, "big") + ssrc.to_bytes(4, "big"))
                        pkt += payload
                        ts += 160
                    seq = (seq + 1) & 0xFFFF
                    ts &= 0xFFFFFFFF
                    sock.sendto(bytes(pkt), self.remote_rtp)
                except OSError:
                    break
            time.sleep(0.004)



# --------------------------------------------------------------------------- linee informative (voce)
SERVICE_LABEL = {"directory": "elenco interni", "news": "notizie", "weather": "meteo", "time": "ora e data", "music": "musica",
                 "messages": "ascolto messaggi", "voicemail": "segreteria", "pageall": "annuncio a tutti"}
_MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
         "novembre", "dicembre"]
_GIORNI = ["lunedi'", "martedi'", "mercoledi'", "giovedi'", "venerdi'", "sabato", "domenica"]
_ORD = ["Prima", "Seconda", "Terza", "Quarta", "Quinta", "Sesta", "Settima", "Ottava"]


def info_exts():
    """Interni delle linee informative; chi ha una vecchia config trova comunque la musica (84)."""
    return {**DEFAULTS["info_exts"], **(CFG.get("info_exts") or {})}


def service_kind(user):
    """Che servizio vocale corrisponde all'interno composto (oppure None)."""
    user = str(user or "")
    if not user:
        return None
    if user == str(CFG.get("directory_ext", "") or ""):
        return "directory"
    if CFG.get("intercom_enabled", True) and CFG.get("page_all_enabled", True) and user == str(CFG.get("page_all_code", "700")):
        return "pageall"
    if CFG.get("voicemail_enabled", True) and user == str(CFG.get("voicemail_ext", "") or "").strip():
        return "messages"
    if CFG.get("info_enabled", True):
        for k, e in info_exts().items():
            if str(e) == user and k in ("news", "weather", "time", "music"):
                return k
    return None


def temp_it(x):
    n = int(round(x))
    return ("meno " if n < 0 else "") + ("un grado" if abs(n) == 1 else num_it(abs(n)) + " gradi")


def news_text():
    fl = feeds()
    if not fl:
        return "Non c'e' nessun feed di notizie configurato."
    parts = []
    for f in fl[:2]:
        try:
            items = parse_feed(web_get(f["url"], ttl=300))[:5]
        except Exception as e:  # noqa
            log.warning("Notizie vocali: %s non raggiungibile (%s)", f.get("name", f["url"]), e)
            continue
        if not items:
            continue
        parts.append(f"Ultime notizie da {f.get('name', 'internet')}.")
        for i, (t, d, ts) in enumerate(items):
            t = re.sub(r"[+*\"]+", " ", t).replace("&", " e ")
            t = re.sub(r"\s+", " ", t).strip(" .")
            parts.append(f"{_ORD[i]} notizia. {t}.")
    if not parts:
        return "Le notizie non sono disponibili in questo momento. Riprova tra poco."
    parts.append("Fine delle notizie.")
    return " ".join(parts)


def weather_text():
    try:
        got = weather_fetch()
    except Exception as e:  # noqa
        log.warning("Meteo vocale: %s", e)
        return "Il meteo non e' disponibile in questo momento. Riprova tra poco."
    if not got:
        return "Non trovo la citta' del meteo. Cambiala dal programma."
    r, w, _ = got
    c, d = w["current"], w["daily"]
    out = [f"Meteo a {r.get('name', '')}.",
           f"In questo momento ci sono {temp_it(c['temperature_2m'])}, {WX_CODES.get(c['weather_code'], '')}."]
    for i, nome in enumerate(("Oggi", "Domani", "Dopodomani")[:len(d["time"])]):
        frase = (f"{nome}: minima {temp_it(d['temperature_2m_min'][i])}, massima {temp_it(d['temperature_2m_max'][i])}, "
                 f"{WX_CODES.get(d['weather_code'][i], '')}")
        pr = (d.get("precipitation_probability_max") or [None] * 3)[i]
        if pr is not None and pr >= 30:
            frase += f", probabilita' di pioggia {num_it(int(round(pr / 10.0)) * 10)} per cento"
        out.append(frase + ".")
    return " ".join(out)


def time_info_text():
    t = time.localtime()
    giorno = "primo" if t.tm_mday == 1 else num_it(t.tm_mday)
    anno = "duemila" + (num_it(t.tm_year - 2000) if t.tm_year % 100 else "")
    return f"{time_text(t.tm_hour, t.tm_min)} Oggi e' {_GIORNI[t.tm_wday]} {giorno} {_MESI[t.tm_mon - 1]} {anno}."


def service_text(kind):
    return {"news": news_text, "weather": weather_text, "time": time_info_text}.get(kind, directory_text)()


_PREPARED = {}


def prepared_text(kind):
    """Se il testo e' stato preparato da poco (e la voce e' gia' pronta) lo uso, cosi' la chiamata parte subito."""
    hit = _PREPARED.get(kind)
    if kind != "time" and hit and time.time() - hit[0] < 900:
        return hit[1]
    return service_text(kind)


class InfoPrewarm(threading.Thread):
    """In background prepara la voce di elenco interni, notizie e meteo, cosi' quando chiami non c'e' attesa."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop_event = threading.Event()

    def stop(self):
        self.stop_event.set()

    def run(self):
        if self.stop_event.wait(3):
            return
        while not self.stop_event.is_set():
            try:
                if CFG.get("piper_model"):
                    tts_wav("Pronto.")                  # carica la voce Piper in memoria
                kinds = ["directory"] + (["news", "weather"] if CFG.get("info_enabled", True) else [])
                for k in kinds:
                    if self.stop_event.is_set():
                        break
                    text = service_text(k)
                    for pt in (0, 8):
                        announcement_audio(pt, text)
                    _PREPARED[k] = (time.time(), text)
            except Exception as e:  # noqa
                log.warning("Preparazione delle voci: %s", e)
            self.stop_event.wait(600)


# --------------------------------------------------------------------------- sveglie (chiamate in uscita)
DAYS_IT = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
_UNITS_IT = ["zero", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove", "dieci", "undici",
             "dodici", "tredici", "quattordici", "quindici", "sedici", "diciassette", "diciotto", "diciannove"]
_TENS_IT = {2: "venti", 3: "trenta", 4: "quaranta", 5: "cinquanta", 6: "sessanta", 7: "settanta", 8: "ottanta", 9: "novanta"}


def num_it(n):
    if n >= 100:
        return "cento"
    if n < 20:
        return _UNITS_IT[n]
    t, u = divmod(n, 10)
    w = _TENS_IT[t]
    if u == 0:
        return w
    return (w[:-1] if u in (1, 8) else w) + _UNITS_IT[u]


def parse_days(txt):
    """'lun-ven', 'tutti', 'lun,mer,ven', 'sab-dom' -> [0..6]."""
    t = str(txt or "tutti").strip().lower()
    if t in ("", "tutti", "ogni giorno", "sempre"):
        return list(range(7))
    out = set()
    for part in t.replace(" ", "").split(","):
        a, _, b = part.partition("-")
        if a[:3] not in DAYS_IT or (b and b[:3] not in DAYS_IT):
            raise ValueError(f"giorni non validi: {txt!r} (esempi: tutti, lun-ven, sab-dom, lun,mer,ven)")
        i = DAYS_IT.index(a[:3])
        j = DAYS_IT.index(b[:3]) if b else i
        while True:
            out.add(i)
            if i == j:
                break
            i = (i + 1) % 7
    return sorted(out)


def days_label(days):
    d = sorted(days)
    if d == list(range(7)):
        return "tutti i giorni"
    if d == list(range(5)):
        return "lun-ven"
    if d == [5, 6]:
        return "sab-dom"
    return ",".join(DAYS_IT[i] for i in d)


def time_text(h, m):
    if h == 0:
        ora = "mezzanotte"
    elif h == 12:
        ora = "mezzogiorno"
    elif h == 1:
        ora = "l'una"
    else:
        ora = "le " + num_it(h)
    verbo = "E'" if h in (0, 1, 12) else "Sono"
    if m == 0:
        mins = "" if h in (0, 12) else " in punto"
    elif m == 15:
        mins = " e un quarto"
    elif m == 30:
        mins = " e mezza"
    else:
        mins = " e " + num_it(m)
    return f"{verbo} {ora}{mins}."


def alarm_text(a, now=None):
    now = now or time.localtime()
    saluto = "Buongiorno." if now.tm_hour < 12 else "Buon pomeriggio." if now.tm_hour < 18 else "Buonasera."
    custom = str(a.get("text") or "").strip()
    return f"{saluto} {time_text(now.tm_hour, now.tm_min)} Questa e' la sveglia. {custom}".strip()


def alarm_audio(text, pt, repeat):
    key = ("alarm", hashlib.md5(text.encode()).hexdigest(), pt, repeat)
    if key not in _AUDIO_CACHE:
        beep = [int(7000 * math.sin(2 * math.pi * 880 * i / 8000)) for i in range(1600)]
        gap = [0] * 1200
        intro = beep + gap + beep + gap + beep + [0] * 4000
        wav = tts_wav(text)
        if wav:
            body = [0] * 2000 + load_pcm8k(wav, 180) + [0] * 12000
        else:
            log.warning("Sveglia: nessuna voce disponibile (Windows: SAPI; Linux: espeak-ng; oppure tts_command in "
                        "config.json). Suonero' solo dei bip.")
            body = (beep + [0] * 4000) * 4
        _AUDIO_CACHE[key] = encode_pcm(intro + body * max(1, int(repeat)), pt)
    return _AUDIO_CACHE[key]


def parse_sdp(text):
    """(ip, porta, pt G.711) dal primo m=audio, oppure None."""
    ip = port = None
    pts, sess_ip, sec = [], None, "s"
    for ln in text.replace("\r\n", "\n").split("\n"):
        if ln.startswith("m="):
            if ln.startswith("m=audio") and not pts:
                sec = "audio"
                parts = ln.split(" ")
                try:
                    port = int(parts[1])
                except (IndexError, ValueError):
                    return None
                pts = parts[3:]
            else:
                sec = "other"
        elif ln.startswith("c=IN IP4 "):
            if sec == "s":
                sess_ip = ln.split()[2]
            elif sec == "audio":
                ip = ln.split()[2]
    ip = ip or sess_ip
    pt = 0 if "0" in pts else 8 if "8" in pts else None
    return (ip, port, pt) if ip and port and pt is not None and ip != "0.0.0.0" else None


ALARM_ACTIVE = set()
_ALARM_FIRED = set()


class AlarmCall(threading.Thread):
    """Chiamata in uscita dal server verso un interno registrato: squilla, e quando rispondi legge il messaggio."""

    def __init__(self, srv, ext, text, label="SVEGLIA", repeat=None):
        super().__init__(daemon=True)
        self.srv, self.ext, self.text, self.label, self.repeat = srv, ext, text, label, repeat
        self.q = queue.Queue()
        self.stop_event = threading.Event()
        self.cid = ""

    def log(self, level, msg, *args):
        getattr(log, level)(self.label + ": " + msg, *args)

    # ---- messaggi SIP verso il telefono
    def _req(self, method, uri, to_hdr, cseq, extra=(), body=""):
        L = [f"{method} {uri} SIP/2.0",
             f"Via: SIP/2.0/UDP {self.local}:{self.srv.port};branch=z9hG4bK{secrets.token_hex(6)}",
             "Max-Forwards: 70", f"From: {self.from_hdr}", f"To: {to_hdr}", f"Call-ID: {self.cid}",
             f"CSeq: {cseq}", *extra, f"Content-Length: {len(body.encode())}"]
        return ("\r\n".join(L) + "\r\n\r\n" + body).encode()

    def attempt(self):
        srv = self.srv
        r = srv.reg.get(self.ext)
        if not r or r["exp"] < time.time():
            self.log("warning", "l'interno %s non e' registrato (telefono spento o scollegato)", self.ext)
            return False
        addr = r["addr"]
        self.local = local_ip_for(addr[0])
        srv.my_ips.add(self.local)
        self.cid = secrets.token_hex(8) + "@" + self.local
        self.from_hdr = f"\"Sveglia\" <sip:sveglia@{self.local}>;tag={secrets.token_hex(4)}"
        uri = f"sip:{self.ext}@{addr[0]}:{addr[1]}"
        to0 = f"<sip:{self.ext}@{addr[0]}>"
        sock = bind_rtp_socket()
        sock.setblocking(False)
        srv.outcalls[self.cid] = self
        sdp = (f"v=0\r\no=cisco_voip 1 1 IN IP4 {self.local}\r\ns=Sveglia\r\nc=IN IP4 {self.local}\r\nt=0 0\r\n"
               f"m=audio {sock.getsockname()[1]} RTP/AVP 0 8\r\na=rtpmap:0 PCMU/8000\r\na=rtpmap:8 PCMA/8000\r\n"
               "a=ptime:20\r\na=sendrecv\r\n")
        try:
            srv.send(self._req("INVITE", uri, to0, "1 INVITE",
                               [f"Contact: <sip:sveglia@{self.local}:{srv.port}>", "Content-Type: application/sdp"], sdp), addr)
            self.log("info", "chiamo l'interno %s (%s:%s)", self.ext, addr[0], addr[1])
            t_end, to_hdr, ans, ringing = time.monotonic() + 45, to0, None, False
            while time.monotonic() < t_end and not self.stop_event.is_set():
                try:
                    m, _ = self.q.get(timeout=0.5)
                except queue.Empty:
                    continue
                if m.is_req:
                    continue
                if m.status < 200:
                    if m.status in (180, 183) and not ringing:
                        ringing = True
                        self.log("info", "il telefono %s sta squillando", self.ext)
                    continue
                to_hdr = m.get("to", to0)
                if m.status >= 300:
                    ack = self._req("ACK", uri, to_hdr, "1 ACK")
                    srv.send(ack, addr)
                    self.log("warning", "il telefono risponde: %s", m.start)
                    return False
                ans = m
                break
            if not ans:
                srv.send(self._req("CANCEL", uri, to0, "1 CANCEL"), addr)
                self.log("warning", "nessuna risposta dall'interno %s", self.ext)
                time.sleep(1.5)
                return False
            cm = re.search(r"<([^>]+)>", ans.get("contact", ""))
            ruri = cm.group(1) if cm else uri
            srv.send(self._req("ACK", ruri, to_hdr, "1 ACK"), addr)
            offer = parse_sdp(ans.body.decode("utf-8", "replace")) if ans.body else None
            if not offer:
                self.log("warning", "risposta senza audio utilizzabile")
                srv.send(self._req("BYE", ruri, to_hdr, "2 BYE"), addr)
                return True
            ip, port, pt = offer
            self.log("info", "risposto da %s, leggo il messaggio", self.ext)
            audio = alarm_audio(self.text, pt, self.repeat or CFG.get("alarm_repeat", 2))
            st, dst, nxt, bye_by_phone = RtpStream(audio, pt, loop=False), (ip, port), time.monotonic(), False
            t_max = time.monotonic() + 180
            while not self.stop_event.is_set() and not st.finished and time.monotonic() < t_max:
                try:
                    m, a = self.q.get_nowait()
                    if m.is_req and m.method == "BYE":
                        srv.send(make_reply(m, 200, "OK"), a)
                        bye_by_phone = True
                        break
                except queue.Empty:
                    pass
                now = time.monotonic()
                if now >= nxt:
                    pkt = st.next_packet()
                    if pkt:
                        try:
                            sock.sendto(pkt, dst)
                        except OSError:
                            pass
                    nxt += 0.02
                    if now - nxt > 0.2:
                        nxt = now
                    continue
                try:
                    _, a = sock.recvfrom(2048)
                    if a[0] == dst[0]:
                        dst = a
                except (BlockingIOError, OSError):
                    time.sleep(min(0.004, max(0.0, nxt - now)))
            if not bye_by_phone:
                srv.send(self._req("BYE", ruri, to_hdr, "2 BYE"), addr)
                time.sleep(0.5)
            self.log("info", "chiamata conclusa")
            return True
        finally:
            srv.outcalls.pop(self.cid, None)
            sock.close()

    def run(self):
        try:
            n = max(1, int(CFG.get("alarm_attempts", 3))) if self.label == "SVEGLIA" else 1
            for i in range(n):
                if self.stop_event.is_set():
                    break
                if self.attempt():
                    break
                if i + 1 < n:
                    wait = max(1, int(CFG.get("alarm_retry_min", 5))) * 60
                    self.log("info", "riprovo tra %d minuti (tentativo %d di %d)", wait // 60, i + 2, n)
                    if self.stop_event.wait(wait):
                        break
        except Exception as e:  # noqa
            log.error("Sveglia: %s", e)
        finally:
            ALARM_ACTIVE.discard(self.ext)


def start_alarm(srv, ext, text, label="SVEGLIA", repeat=None):
    if ext in ALARM_ACTIVE:
        log.info("%s: l'interno %s e' gia' in corso", label, ext)
        return False
    ALARM_ACTIVE.add(ext)
    th = AlarmCall(srv, ext, text, label, repeat)
    srv.alarm_threads.append(th)
    th.start()
    return True


def check_alarms(srv):
    """Da chiamare ogni pochi secondi: fa partire le sveglie dell'ora corrente."""
    if srv is None:
        return
    now = time.localtime()
    hm = time.strftime("%H:%M", now)
    for i, a in enumerate(CFG.get("alarms", [])):
        try:
            if not a.get("enabled", True) or str(a.get("time", "")).strip() != hm or now.tm_wday not in a.get("days", range(7)):
                continue
        except Exception:  # noqa
            continue
        key = (i, time.strftime("%Y-%m-%d", now), hm)
        if key in _ALARM_FIRED:
            continue
        _ALARM_FIRED.add(key)
        if len(_ALARM_FIRED) > 200:
            _ALARM_FIRED.clear()
            _ALARM_FIRED.add(key)
        log.info("SVEGLIA %s per l'interno %s", hm, a.get("ext"))
        start_alarm(srv, str(a.get("ext")), alarm_text(a, now))


def request_alarm_test(srv, ext):
    """Prova subito la sveglia di un interno (direttamente, oppure tramite il server in background)."""
    a = next((x for x in CFG.get("alarms", []) if str(x.get("ext")) == str(ext)), {})
    if srv is not None:
        return start_alarm(srv, str(ext), alarm_text(a))
    if read_status() is None:
        return None
    ALARM_PATH.write_text(json.dumps({"ext": str(ext)}), "utf-8")
    return True


def request_call(srv, exts, text="", label="CHIAMATA", repeat=1):
    """Il server chiama uno o piu' interni e legge un messaggio. Ritorna gli interni avviati (None = server fermo)."""
    text = (text or "").strip() or "Chiamata dal centralino."
    exts = [str(e) for e in exts]
    if srv is not None:
        return [e for e in exts if start_alarm(srv, e, text, label, repeat)]
    if read_status() is None:
        return None
    ALARM_PATH.write_text(json.dumps({"exts": exts, "text": text, "label": label, "repeat": repeat}), "utf-8")
    return []


def process_alarm_request(srv):
    try:
        d = json.loads(ALARM_PATH.read_text("utf-8"))
        ALARM_PATH.unlink(missing_ok=True)
    except (OSError, ValueError):
        return
    if "exts" in d:
        request_call(srv, d["exts"], d.get("text", ""), d.get("label", "CHIAMATA"), d.get("repeat", 1))
    else:
        request_alarm_test(srv, d.get("ext", ""))


# --------------------------------------------------------------------------- suonerie e sfondi
def load_pcm8k(path, maxsec=2.1):
    """Ritorna lista di campioni int16 a 8000 Hz mono (max 'maxsec' secondi)."""
    path = Path(path)
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000",
                            "-t", str(maxsec), "-f", "s16le", "-"], capture_output=True)
        if r.returncode == 0 and r.stdout:
            return list(struct.unpack("<%dh" % (len(r.stdout) // 2), r.stdout[: len(r.stdout) // 2 * 2]))
    if path.suffix.lower() != ".wav":
        raise RuntimeError("serve ffmpeg per convertire " + path.name + " (oppure usa un .wav)")
    with wave.open(str(path), "rb") as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        if maxsec:
            n = min(n, int(maxsec * rate) + 1)      # non carico file da ore: servono solo i primi secondi
        raw = w.readframes(n)
    if sw == 2:
        vals = struct.unpack("<%dh" % (len(raw) // 2), raw)
    elif sw == 1:
        vals = [(b - 128) * 256 for b in raw]
    else:
        raise RuntimeError("WAV non supportato (usa 8 o 16 bit, oppure installa ffmpeg)")
    mono = [sum(vals[i:i + ch]) // ch for i in range(0, len(vals) - ch + 1, ch)]
    out = []
    ratio = rate / 8000.0
    if ratio > 1.0:        # riduco la frequenza con una media: evita il fruscio che darebbe il semplice salto di campioni
        acc = [0]
        for v in mono:
            acc.append(acc[-1] + v)
        n = len(mono)
        for i in range(int(n / ratio)):
            a, b = int(i * ratio), min(n, max(int(i * ratio) + 1, int((i + 1) * ratio)))
            out.append((acc[b] - acc[a]) // max(1, b - a))
        return out[: int(maxsec * 8000)] if maxsec else out
    for i in range(int(len(mono) / ratio)):
        pos = i * ratio
        j = int(pos)
        frac = pos - j
        a = mono[j]
        b = mono[j + 1] if j + 1 < len(mono) else a
        out.append(int(a + (b - a) * frac))
    return out[: int(maxsec * 8000)] if maxsec else out


def lin2ulaw(s):
    s = max(-32635, min(32635, s))
    sign = 0x80 if s < 0 else 0
    s = abs(s) + 0x84
    exp, mask = 7, 0x4000
    while exp > 0 and not (s & mask):
        exp -= 1
        mask >>= 1
    mant = (s >> (exp + 3)) & 0x0F
    return (~(sign | (exp << 4) | mant)) & 0xFF


def to_cisco_ring(path):
    """PCM u-law 8kHz 8bit raw, multiplo di 240, bordi a zero. Durata massima: 'ring_max_sec' (default 5 s;
    la documentazione Cisco parla di 16080 campioni = 2 s, ma il limite reale va provato sul telefono)."""
    try:
        mx = max(1.0, min(30.0, float(CFG.get("ring_max_sec", 5))))
    except (TypeError, ValueError):
        mx = 5.0
    pcm = load_pcm8k(path, mx + 1)[: int(mx * 8000) // 240 * 240]
    if not pcm:
        raise RuntimeError("audio vuoto")
    pcm += [0] * ((-len(pcm)) % 240)
    f = min(240, len(pcm) // 2)
    for i in range(f):
        pcm[i] = pcm[i] * i // f
        pcm[-1 - i] = pcm[-1 - i] * i // f
    return bytes(lin2ulaw(v) for v in pcm)


def build_ringtones():
    CUSTOM_RING.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in CUSTOM_RING.iterdir() if p.suffix.lower() in AUD_EXT)
    if not files:
        for n in ("Ringlist.xml", "ringlist.dat"):
            (TFTP_DIR / n).unlink(missing_ok=True)
        return
    rings = []
    for p in files:
        try:
            name = safe_name(p.stem)
            (TFTP_DIR / f"{name}.raw").write_bytes(to_cisco_ring(p))
            rings.append((p.stem[:24], f"{name}.raw"))
            log.info("Suoneria pronta: %s", p.name)
        except Exception as e:  # noqa
            log.warning("Suoneria %s saltata: %s", p.name, e)
    if rings:
        xml = "<CiscoIPPhoneRingList>\n" + "".join(
            f"  <Ring><DisplayName>{escape(d)}</DisplayName><FileName>{f}</FileName></Ring>\n" for d, f in rings
        ) + "</CiscoIPPhoneRingList>\n"
        (TFTP_DIR / "Ringlist.xml").write_text(xml, "utf-8")
        (TFTP_DIR / "ringlist.dat").write_text("".join(f"{d}\t{f}\r\n" for d, f in rings), "utf-8")


WALL_SPECS = [("320x212x12", (320, 212), (139, 109), False),   # 7970/7971
              ("320x212x16", (320, 212), (139, 109), False),   # 7945/7965
              ("320x196x4", (320, 196), (80, 49), True)]       # 7941/7961 (grigi)


def build_wallpapers():
    CUSTOM_WALL.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in CUSTOM_WALL.iterdir() if p.suffix.lower() in IMG_EXT)
    if not files:
        return
    try:
        from PIL import Image, ImageOps
    except ImportError:
        log.warning("Per gli sfondi serve Pillow:  pip install pillow")
        return
    for res, size, tsize, gray in WALL_SPECS:
        d = TFTP_DIR / "Desktops" / res
        d.mkdir(parents=True, exist_ok=True)
        items = []
        for p in files:
            try:
                name = safe_name(p.stem)
                im = Image.open(p).convert("RGB")
                for img, fn in ((ImageOps.fit(im, size, Image.LANCZOS), f"{name}.png"),
                                (ImageOps.fit(im, tsize, Image.LANCZOS), f"TN-{name}.png")):
                    if gray:
                        g = img.convert("L").point(lambda v: v >> 4)
                        pi = Image.frombytes("P", g.size, g.tobytes())
                        pi.putpalette([i * 17 for i in range(16) for _ in range(3)])
                        pi.save(d / fn, bits=4)
                    else:
                        img.save(d / fn)
                items.append(name)
            except Exception as e:  # noqa
                log.warning("Sfondo %s saltato: %s", p.name, e)
        xml = "<CiscoIPPhoneImageList>\n" + "".join(
            f'  <ImageItem Image="TFTP:Desktops/{res}/TN-{n}.png" URL="TFTP:Desktops/{res}/{n}.png"/>\n'
            for n in items) + "</CiscoIPPhoneImageList>\n"
        (d / "List.xml").write_text(xml, "utf-8")
    log.info("Sfondi pronti: %s", ", ".join(p.name for p in files))


# --------------------------------------------------------------------------- main
# --------------------------------------------------------------------------- esecuzione in background
TASK_NAME = "CiscoVoip"
SERVICE_NAME = "cisco-voip"
SERVICE_PATH = Path("/etc/systemd/system/cisco-voip.service")


def script_path():
    return Path(sys.executable).resolve() if FROZEN else Path(__file__).resolve()


def launch_args():
    """Comando per rilanciare il programma (da solo se e' un .exe, altrimenti python + script)."""
    return [str(script_path())] if FROZEN else [sys.executable, str(script_path())]


def setup_logging(headless):
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.setLevel(logging.INFO)
    if headless:
        from logging.handlers import RotatingFileHandler
        h = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S"))
    else:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
    root.addHandler(h)


def _run(cmd, **kw):
    quiet = {"creationflags": 0x08000000} if os.name == "nt" else {}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, **quiet, **kw)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def windows_task_cmd():
    py = Path(sys.executable)
    exe = py.with_name("pythonw.exe")
    exe = exe if exe.exists() else py
    tr = f'"{script_path()}" --headless' if FROZEN else f'"{exe}" "{script_path()}" --headless'
    return ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", tr, "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"]


def systemd_unit_text():
    return (f"[Unit]\nDescription=Server telefoni Cisco (TFTP, SIP)\nAfter=network-online.target\n"
            f"Wants=network-online.target\n\n[Service]\nWorkingDirectory={BASE}\n"
            f"ExecStart={' '.join(launch_args())} --headless\nRestart=always\nRestartSec=5\n\n"
            f"[Install]\nWantedBy=multi-user.target\n")


def install_background():
    """Registra l'avvio automatico in background. Ritorna (ok, messaggio)."""
    if os.name == "nt":
        ok, out = _run(windows_task_cmd())
        return ok, ("Avvio automatico installato: parte da solo ad ogni accesso a Windows, senza finestre."
                    if ok else "Installazione non riuscita (serve il prompt come amministratore): " + out)
    if sys.platform.startswith("linux") and shutil.which("systemctl"):
        if os.geteuid() != 0:
            return False, "Servono i privilegi di root: riprova con sudo."
        SERVICE_PATH.write_text(systemd_unit_text(), "utf-8")
        _run(["systemctl", "daemon-reload"])
        ok, out = _run(["systemctl", "enable", "--now", SERVICE_NAME])
        return ok, ("Servizio installato e avviato (systemd)." if ok else "systemctl: " + out)
    return False, "Avvio automatico non supportato su questo sistema."


def stop_background():
    """Ferma il server in background (usa il file con il numero del processo)."""
    try:
        pid = int(PID_PATH.read_text().strip())
    except Exception:  # noqa
        return False, "Nessun server in background in esecuzione."
    try:
        if os.name == "nt":
            ok, out = _run(["taskkill", "/PID", str(pid), "/F"])
        else:
            os.kill(pid, signal.SIGTERM)
            ok, out = True, ""
    except Exception as e:  # noqa
        ok, out = False, str(e)
    time.sleep(0.5)
    if ok:
        PID_PATH.unlink(missing_ok=True)
        STATUS_PATH.unlink(missing_ok=True)
    return ok, "Server in background fermato." if ok else "Non riesco a fermarlo: " + out


def start_background_now():
    if os.name == "nt":
        return _run(["schtasks", "/Run", "/TN", TASK_NAME])
    if shutil.which("systemctl"):
        return _run(["systemctl", "start", SERVICE_NAME])
    return False, "non supportato"


def remove_background():
    stop_background()
    if os.name == "nt":
        ok, out = _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
        return ok, "Avvio automatico rimosso." if ok else out
    if SERVICE_PATH.exists():
        _run(["systemctl", "disable", "--now", SERVICE_NAME])
        SERVICE_PATH.unlink(missing_ok=True)
        _run(["systemctl", "daemon-reload"])
        return True, "Servizio rimosso."
    return False, "Nessun avvio automatico installato."


def banner(ip):
    sip79x1, p0s3 = detect_firmware()
    print(f"""
==============================================================
 Server IP: {ip}
 Firmware 7941/7961...: {sip79x1 or 'nessuno in tftp/ (i telefoni terranno quello che hanno)'}
 Firmware 7940/7960...: {p0s3 or 'nessuno in tftp/ (i telefoni terranno quello che hanno)'}
 Telefoni noti: {len(CFG['phones'])}   auto-provisioning: {'ON' if CFG['auto_provision'] else 'OFF'}

 COME FAR TROVARE IL SERVER AI TELEFONI (una delle due):
  a) DHCP del router: opzione 150 = {ip}  (7941/7961/7970...)  e/o  opzione 66 = {ip}  (7940/7960)
     esempio dnsmasq:  dhcp-option=150,{ip}   dhcp-option=66,{ip}
  b) A mano sul telefono: Impostazioni -> Configurazione di rete -> sblocca con **#
     -> "TFTP Server 1" (alternate TFTP = Si) = {ip}
 Poi riavvia il telefono (tieni premuto # all'accensione per il reset di fabbrica se serve).
==============================================================
""")


def main():
    global SERVER_IP, CFG
    ap = argparse.ArgumentParser(description="Server tutto-in-uno per telefoni Cisco SIP")
    ap.add_argument("--ip", help="IP del server (default: auto)")
    ap.add_argument("--tftp-port", type=int, default=69)
    ap.add_argument("--sip-port", type=int, default=5060)
    ap.add_argument("--sntp-port", type=int, default=123)
    ap.add_argument("--http-port", type=int, default=None, help="porta del server web (default da config: 8080)")
    ap.add_argument("--headless", action="store_true",
                    help="modalita' in background: nessuna finestra, log su cisco_voip.log")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("install-background", help="avvio automatico in background (Windows: attivita' pianificata; Linux: systemd)")
    sub.add_parser("remove-background", help="rimuove l'avvio automatico e ferma il server in background")
    sub.add_parser("stop", help="ferma il server in background")
    a = sub.add_parser("add", help="aggiungi un telefono")
    a.add_argument("mac")
    a.add_argument("ext")
    a.add_argument("name", nargs="?")
    sub.add_parser("list", help="elenca i telefoni")
    pe = sub.add_parser("peer", help="collega il server di un'altra casa")
    pe.add_argument("prefix", help="prefisso degli interni dell'altra casa, es. 2")
    pe.add_argument("host", help="IP Tailscale del server dell'altra casa")
    pe.add_argument("port", nargs="?", type=int, default=5060)
    rb = sub.add_parser("reboot", help="riavvia da remoto i telefoni registrati (tutti, o solo l'interno indicato)")
    rb.add_argument("ext", nargs="?", help="interno da riavviare, es. 101 (senza: tutti)")
    al = sub.add_parser("alarm", help="sveglie: alarm add 101 06:30 --days lun-ven | list | remove N | test 101")
    al.add_argument("action", choices=["add", "list", "remove", "test"])
    al.add_argument("a", nargs="*", help="add: interno ora | remove: numero | test: interno")
    al.add_argument("--days", default="tutti", help="tutti, lun-ven, sab-dom, lun,mer,ven")
    al.add_argument("--text", default="", help="frase in piu' letta dopo l'ora")
    fe = sub.add_parser("firstext", help="primo interno assegnato ai telefoni nuovi, es. 201")
    fe.add_argument("n", type=int)
    args = ap.parse_args()

    setup_logging(args.headless)
    CFG = load_cfg()
    TFTP_DIR.mkdir(exist_ok=True)

    if args.cmd in ("install-background", "remove-background", "stop"):
        fn = {"install-background": install_background, "remove-background": remove_background,
              "stop": stop_background}[args.cmd]
        ok, msg = fn()
        print(msg)
        sys.exit(0 if ok else 1)

    if args.cmd == "add":
        mac = norm_mac(args.mac)
        if len(mac) != 12:
            sys.exit("MAC non valido")
        CFG["phones"][mac] = {"ext": args.ext, "name": args.name or f"Telefono {args.ext}",
                              "password": secrets.token_hex(4)}
        save_cfg()
        print("Aggiunto", mac, "->", CFG["phones"][mac])
        return
    if args.cmd == "peer":
        CFG["peers"] = [x for x in CFG["peers"] if str(x.get("prefix")) != args.prefix] + \
                       [{"prefix": args.prefix, "host": args.host, "port": args.port}]
        save_cfg()
        print("Collegamento salvato:", CFG["peers"])
        return
    if args.cmd == "alarm":
        lst = CFG.setdefault("alarms", [])
        if args.action == "add":
            if len(args.a) != 2 or not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", args.a[1]):
                sys.exit("Uso: alarm add INTERNO ORA   (ora nel formato 06:30)")
            h, m = args.a[1].split(":")
            lst.append({"ext": args.a[0], "time": f"{int(h):02d}:{m}", "days": parse_days(args.days),
                        "text": args.text, "enabled": True})
            save_cfg()
            print(f"Sveglia aggiunta: interno {args.a[0]} alle {int(h):02d}:{m} ({days_label(lst[-1]['days'])})")
        elif args.action == "list":
            for i, x in enumerate(lst, 1):
                print(f"{i}. interno {x['ext']}  {x['time']}  {days_label(x.get('days', range(7)))}  "
                      f"{'attiva' if x.get('enabled', True) else 'spenta'}  {x.get('text', '')}")
            if not lst:
                print("Nessuna sveglia.")
        elif args.action == "remove":
            try:
                lst.pop(int(args.a[0]) - 1)
            except (IndexError, ValueError):
                sys.exit("Uso: alarm remove NUMERO   (il numero lo vedi con 'alarm list')")
            save_cfg()
            print("Sveglia rimossa.")
        else:
            if not args.a:
                sys.exit("Uso: alarm test INTERNO")
            r = request_alarm_test(None, args.a[0])
            if r is None:
                sys.exit("Nessun server in background attivo: avvialo con --headless (o usa il pulsante nella finestra).")
            print("Richiesta inviata (vedi cisco_voip.log).")
        return
    if args.cmd == "reboot":
        r = request_reboot(None, [args.ext] if args.ext else None)
        if r is None:
            sys.exit("Nessun server in background attivo: avvialo con --headless (o usa il pulsante nella finestra).")
        print("Richiesta di riavvio inviata (vedi cisco_voip.log).")
        return
    if args.cmd == "firstext":
        CFG["first_extension"] = args.n
        save_cfg()
        print("Primo interno automatico:", args.n)
        return
    if args.cmd == "list":
        for mac, p in CFG["phones"].items():
            print(mac, p["ext"], p["name"])
        return

    ip = args.ip or (CFG["server_ip"] if CFG["server_ip"] != "auto" else detect_ip())
    SERVER_IP = ip
    save_cfg()
    build_ringtones()
    build_wallpapers()
    banner(ip)

    def fatal(msg):
        log.error(msg)
        sys.exit(msg)

    try:
        servers = [TftpServer(args.tftp_port), SipServer(args.sip_port)]
    except PermissionError:
        fatal("Permesso negato sulle porte 69/123: avvia con sudo (Linux/Mac) o come amministratore (Windows).")
    except OSError as e:
        fatal(f"Impossibile aprire una porta ({e}). Un altro server TFTP/SIP e' gia' attivo?")
    if CFG["enable_sntp"]:
        try:
            servers.append(SntpServer(args.sntp_port))
        except OSError as e:
            sntp_failed(e)
    try:
        servers.append(IdleHttpServer(args.http_port or int(CFG.get("http_port", 8080))))
    except OSError as e:
        log.warning("Server web non avviato (%s): immagine a telefono inattivo e rubrica non disponibili", e)
    try:
        servers.append(InfoPrewarm())
        servers.append(SccpProbe(2000))
    except OSError:
        pass
    for sv in servers:
        sv.start()
    sip = next(x for x in servers if isinstance(x, SipServer))
    if args.headless:
        PID_PATH.write_text(str(os.getpid()))
    log.info("Server attivi su %s%s. Accendi i telefoni. [versione %s, cartella %s]", ip,
             " (in background)" if args.headless else ". Ctrl+C per uscire", PROG_VERSION, BASE)

    stop_flag = threading.Event()
    for sg in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, sg):
            try:
                signal.signal(getattr(signal, sg), lambda *a: stop_flag.set())
            except (ValueError, OSError):
                pass
    while not stop_flag.wait(3):
        reload_cfg_if_changed()
        process_reboot_request(sip)
        process_alarm_request(sip)
        check_alarms(sip)
        if args.headless:
            write_status(sip)
    for sv in servers:
        sv.stop()
    if args.headless:
        PID_PATH.unlink(missing_ok=True)
        STATUS_PATH.unlink(missing_ok=True)
    log.info("Server fermati.")


# =========================================================================== INTERFACCIA GRAFICA
import os
import queue
import io
import tarfile
import zipfile

try:
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog, simpledialog
except ImportError:  # Linux senza python3-tk
    tk = None


def is_admin():
    try:
        if os.name == "nt":
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:  # noqa
        return False


class QueueHandler(logging.Handler):
    def __init__(self, q):
        super().__init__()
        self.q = q

    def emit(self, record):
        self.q.put((record.levelno, self.format(record)))


def _unpack(name, data, out, depth=0):
    """Copia in tftp/ un file; apre zip/tar (anche annidati e .exe autoestraenti zip)."""
    if depth < 4:
        bio = io.BytesIO(data)
        if zipfile.is_zipfile(bio):
            with zipfile.ZipFile(bio) as z:
                for m in z.infolist():
                    if not m.is_dir():
                        _unpack(m.filename, z.read(m), out, depth + 1)
            return
        try:
            with tarfile.open(fileobj=io.BytesIO(data)) as t:
                for m in t.getmembers():
                    if m.isfile():
                        _unpack(m.name, t.extractfile(m).read(), out, depth + 1)
            return
        except tarfile.TarError:
            pass
    n = Path(name.replace("\\", "/")).name
    if n:
        (TFTP_DIR / n).write_bytes(data)
        out.append(n)


def import_firmware(path):
    path = Path(path)
    out = []
    if path.is_dir():
        for f in sorted(path.rglob("*")):
            if f.is_file():
                _unpack(f.name, f.read_bytes(), out)
    else:
        _unpack(path.name, path.read_bytes(), out)
    return out


class PhoneDialog(tk.Toplevel if tk else object):
    def __init__(self, parent, title, mac="", ext="", name="", pw=""):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        labels = ["MAC (12 cifre, sull'etichetta dietro al telefono)", "Interno (numero da comporre)",
                  "Nome mostrato sul display", "Password"]
        self.vars = [tk.StringVar(value=v) for v in (mac, ext, name, pw)]
        for i, lbl in enumerate(labels):
            ttk.Label(self, text=lbl).grid(row=i, column=0, sticky="w", padx=10, pady=5)
            ttk.Entry(self, textvariable=self.vars[i], width=30).grid(row=i, column=1, padx=10, pady=5)
        bar = ttk.Frame(self)
        bar.grid(row=4, column=0, columnspan=2, pady=10)
        ttk.Button(bar, text="Salva", command=self.ok).pack(side="left", padx=6)
        ttk.Button(bar, text="Annulla", command=self.destroy).pack(side="left", padx=6)
        self.grab_set()
        self.wait_window()

    def ok(self):
        mac, ext, name, pw = (v.get().strip() for v in self.vars)
        mac = norm_mac(mac)
        if len(mac) != 12:
            return messagebox.showerror("MAC non valido", "Servono 12 cifre esadecimali.", parent=self)
        if not ext.isdigit():
            return messagebox.showerror("Interno non valido", "L'interno deve essere solo numerico.", parent=self)
        if not name or not pw:
            return messagebox.showerror("Dati mancanti", "Nome e password sono obbligatori.", parent=self)
        self.result = (mac, ext, name, pw)
        self.destroy()


HELP_TEXT = """COME COLLEGARE UN CISCO 7940 AL SERVER  (IP di questo PC: {ip})

METODO A - dal router (comodo se hai piu' telefoni)
  Nelle impostazioni DHCP del router aggiungi:
     opzione 66  (TFTP server)  =  {ip}
     opzione 150                =  {ip}
  Poi riavvia i telefoni. Con dnsmasq:  dhcp-option=66,{ip}   dhcp-option=150,{ip}

METODO B - a mano su ogni telefono
  1. Premi il tasto Impostazioni (Settings) e scegli "Configurazione di rete" (Network Configuration).
  2. Digita  **#  per sbloccare le voci modificabili.
  3. Imposta "Alternate TFTP" = Si  e  "TFTP Server 1" = {ip}.
  4. Premi Salva e lascia che il telefono si riavvii.

DOPO IL COLLEGAMENTO
  - Nel tab "Log" vedrai le richieste del telefono. Il telefono compare nel tab "Telefoni"
    come "registrato" quando e' tutto a posto.
  - Per chiamare, componi l'interno dell'altro telefono (101, 102, ...).
  - Suonerie: sul telefono vai in Impostazioni -> Tipo di suoneria (Ring Type).
  - Immagine a telefono inattivo, musica d'attesa e interno "0" con l'elenco: tab "Servizi".
  - Per non tenere aperta la finestra: tab "Servizi" -> "Avvia in background all'accesso"
    (oppure da prompt:  python cisco_voip_gui.py install-background).
  - Firewall: consenti le porte UDP 69, 5060, 123, 30000-31000 e TCP 8080.

CLIENT SIP DA FUORI CASA (TAILSCALE)
  1. Installa Tailscale su questo PC e sul dispositivo remoto (stesso account) e verifica che siano connessi.
  2. Nel client SIP remoto: server e dominio = l'IP Tailscale di questo PC (lo vedi in alto), utente =
     un interno libero (es. 103), password qualsiasi, trasporto UDP, codec PCMU/PCMA, STUN e ICE spenti.
  3. Per le chiamate tra il telefono e i client Tailscale il programma fa passare da se' anche l'audio
     (nel Log compare "RELAY audio attivo"). Le chiamate solo in LAN restano dirette, come prima.
  4. Firewall di Windows: consenti Python anche sulla rete dell'interfaccia Tailscale (spesso "Pubblica").

SE IL TELEFONO NON FUNZIONA
  - Reset di fabbrica: tieni premuto # mentre lo accendi; quando i tasti linea lampeggiano
    digita  123456789*0#  (cancella anche le impostazioni di rete: rifai il metodo B).
  - Se nel Log vedi "NON TROVATO" per un file del firmware, il telefono sta cercando un
    firmware che non hai importato: usa il tab "Firmware".
  - Un 7940 con firmware SCCP (quello originale) richiede di caricare il firmware SIP,
    a volte passando da una versione intermedia.
"""


class App(tk.Tk if tk else object):
    def __init__(self):
        super().__init__()
        self.title("Gestore telefoni Cisco 7940 (SIP)")
        self.geometry("940x660")
        self.minsize(800, 540)
        self.servers = []
        self.tftp = self.sip = None
        self.managed = None          # stato letto da status.json se il server gira gia' in background
        self.log_pos = 0
        self.logq = queue.Queue()
        h = QueueHandler(self.logq)
        h.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(h)
        logging.getLogger().setLevel(logging.INFO)
        self.build_top()
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        for text, builder in (("Telefoni", self.tab_phones), ("Suonerie", self.tab_rings),
                              ("Firmware", self.tab_firmware), ("Servizi", self.tab_services), ("Logo", self.tab_logo), ("Interfono", self.tab_intercom), ("Telefono", self.tab_softphone), ("Chiama", self.tab_call), ("Messaggi", self.tab_messages), ("Linea esterna", self.tab_trunk), ("Sveglie", self.tab_alarms), ("Altra casa", self.tab_peers), ("Collegamento", self.tab_help),
                              ("Log", self.tab_log)):
            f = ttk.Frame(nb, padding=10)
            nb.add(f, text=text)
            builder(f)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_phones()
        self.refresh_rings()
        self.refresh_fw()
        self.refresh_peers()
        self.refresh_services()
        self.refresh_alarms()
        self.refresh_calllist()
        self.refresh_messages()
        self.refresh_help()
        self.after(200, self.poll_log)
        self.after(1000, self.tick)
        self.after(400, self.start)

    # ---------------------------------------------------------------- barra superiore
    def build_top(self):
        f = ttk.Frame(self, padding=8)
        f.pack(fill="x")
        ttk.Label(f, text="IP di questo PC:").pack(side="left")
        self.ip_var = tk.StringVar(value=detect_ip() if CFG.get("server_ip") == "auto" else CFG["server_ip"])
        self.ip_var.trace_add("write", lambda *a: self.refresh_help())
        ttk.Entry(f, textvariable=self.ip_var, width=16).pack(side="left", padx=6)
        ttk.Button(f, text="Rileva", command=lambda: self.ip_var.set(detect_ip())).pack(side="left")
        self.btn = ttk.Button(f, text="Avvia server", command=self.toggle)
        self.btn.pack(side="left", padx=14)
        self.status = tk.Label(f, text=" FERMO ", fg="white", bg="#b00020", padx=8, pady=2)
        self.status.pack(side="left")
        ts = detect_tailscale_ip()
        ttk.Label(f, text=f"   Tailscale: {ts}" if ts else "   Tailscale: non rilevato").pack(side="left")
        if not is_admin():
            ttk.Label(f, foreground="#b00020",
                      text="  Non sei amministratore: le porte 69/123 non si apriranno (vedi README sotto).").pack(side="left")

    # ---------------------------------------------------------------- tab telefoni
    def tab_phones(self, tab):
        cols = ("mac", "ext", "name", "pw", "stato")
        self.ptree = ttk.Treeview(tab, columns=cols, show="headings", height=10, selectmode="browse")
        for c, t, w in (("mac", "MAC", 140), ("ext", "Interno", 70), ("name", "Nome", 200),
                        ("pw", "Password", 110), ("stato", "Stato", 260)):
            self.ptree.heading(c, text=t)
            self.ptree.column(c, width=w, anchor="w")
        self.ptree.pack(fill="both", expand=True)
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=8)
        ttk.Button(bar, text="Aggiungi telefono", command=self.add_phone).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Modifica", command=self.edit_phone).pack(side="left", padx=6)
        ttk.Button(bar, text="Elimina", command=self.del_phone).pack(side="left", padx=6)
        ttk.Button(bar, text="Riavvia selezionato", command=lambda: self.reboot_phone(False)).pack(side="left", padx=(18, 6))
        ttk.Button(bar, text="Riavvia tutti", command=lambda: self.reboot_phone(True)).pack(side="left", padx=6)
        self.auto_var = tk.BooleanVar(value=CFG["auto_provision"])
        ttk.Checkbutton(tab, variable=self.auto_var, command=self.toggle_auto,
                        text="Assegna automaticamente un interno ai telefoni nuovi che si collegano").pack(anchor="w")
        sl = CFG.get("second_line", "interfono")
        self.line2_var = tk.StringVar(value="doppia" if sl is True else ("no" if sl is False else sl))
        fr = ttk.Frame(tab)
        fr.pack(anchor="w", pady=(4, 0))
        ttk.Label(fr, text="Linea 2 dei telefoni (poi riavvia i telefoni):").pack(side="left")
        for val, txt in (("interfono", "Interfono (7+interno, risposta automatica)"), ("doppia", "Due chiamate insieme (stesso interno)"), ("no", "Nessuna")):
            ttk.Radiobutton(fr, text=txt, value=val, variable=self.line2_var, command=self.toggle_line2).pack(side="left", padx=8)
        self.xml_var = tk.BooleanVar(value=not CFG.get("serve_xml", True))
        ttk.Checkbutton(tab, variable=self.xml_var, command=self.toggle_xml,
                        text="Modalita' classica 7940: non servire la config XML (prova questa se il telefono non "
                             "scarica il firmware). Poi riavvia il telefono.").pack(anchor="w", pady=(4, 0))
        ttk.Label(tab, foreground="#555", wraplength=860,
                  text="Per la maggior parte dei casi basta lasciare questa opzione attiva: accendi il telefono e "
                       "comparira' qui da solo. Cambia poi nome e interno con \"Modifica\". Il MAC e' sull'etichetta "
                       "dietro al telefono (o in Impostazioni -> Informazioni modello).").pack(anchor="w", pady=6)

    def toggle_line2(self):
        with CFG_LOCK:
            CFG["second_line"] = self.line2_var.get()
            save_cfg()

    def selected(self, tree):
        sel = tree.selection()
        return sel[0] if sel else None

    def add_phone(self):
        ext = next_ext()
        d = PhoneDialog(self, "Aggiungi telefono", ext=str(ext), name=f"Telefono {ext}", pw=secrets.token_hex(4))
        if d.result:
            mac, ext, name, pw = d.result
            with CFG_LOCK:
                CFG["phones"][mac] = {"ext": ext, "name": name, "password": pw}
                save_cfg()
            self.refresh_phones()

    def reboot_phone(self, everyone):
        exts = None
        if not everyone:
            mac = self.selected(self.ptree)
            if not mac:
                return messagebox.showinfo("Seleziona un telefono", "Scegli prima un telefono dalla lista.")
            exts = [CFG["phones"][mac]["ext"]]
        r = request_reboot(self.sip, exts)
        if r is None:
            return messagebox.showwarning("Server fermo", "Avvia prima il server: i telefoni si riavviano solo se sono registrati.")
        messagebox.showinfo("Riavvio", "Richiesta inviata. Il telefono si riavvia entro pochi secondi; "
                            "se non lo fa, guarda nel Log la risposta del telefono (RIAVVIO).")

    def edit_phone(self):
        mac = self.selected(self.ptree)
        if not mac:
            return messagebox.showinfo("Seleziona un telefono", "Scegli prima un telefono dalla lista.")
        p = CFG["phones"][mac]
        d = PhoneDialog(self, "Modifica telefono", mac, p["ext"], p["name"], p["password"])
        if d.result:
            nmac, ext, name, pw = d.result
            with CFG_LOCK:
                if nmac != mac:
                    CFG["phones"].pop(mac, None)
                CFG["phones"][nmac] = {"ext": ext, "name": name, "password": pw}
                save_cfg()
            self.refresh_phones()
            messagebox.showinfo("Salvato", "Riavvia il telefono per fargli leggere la nuova configurazione.")

    def del_phone(self):
        mac = self.selected(self.ptree)
        if mac and messagebox.askyesno("Elimina", f"Eliminare il telefono {mac}?"):
            with CFG_LOCK:
                CFG["phones"].pop(mac, None)
                save_cfg()
            self.refresh_phones()

    def toggle_xml(self):
        with CFG_LOCK:
            CFG["serve_xml"] = not self.xml_var.get()
            save_cfg()
        log.info("Config XML %s", "DISATTIVATA (modalita' classica)" if self.xml_var.get() else "attiva")

    def toggle_auto(self):
        with CFG_LOCK:
            CFG["auto_provision"] = bool(self.auto_var.get())
            save_cfg()

    def refresh_phones(self):
        reg = self.sip.reg if self.sip else (self.managed or {})
        with CFG_LOCK:
            phones = dict(CFG["phones"])
        existing = set(self.ptree.get_children())
        for mac in existing - set(phones):
            self.ptree.delete(mac)
        for mac, p in sorted(phones.items(), key=lambda kv: kv[1]["ext"]):
            r = reg.get(p["ext"])
            st = f"● registrato ({r['addr'][0]})" if r and r["exp"] > time.time() else "○ non registrato"
            vals = (mac, p["ext"], p["name"], p["password"], st)
            if mac in existing:
                self.ptree.item(mac, values=vals)
            else:
                self.ptree.insert("", "end", iid=mac, values=vals)

    # ---------------------------------------------------------------- tab suonerie
    def tab_rings(self, tab):
        self.rtree = ttk.Treeview(tab, columns=("name", "dur", "st"), show="headings", height=9, selectmode="browse")
        for c, t, w in (("name", "Suoneria (nome file)", 380), ("dur", "Durata", 90), ("st", "Stato", 200)):
            self.rtree.heading(c, text=t)
            self.rtree.column(c, width=w, anchor="w")
        self.rtree.pack(fill="both", expand=True)
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=8)
        ttk.Button(bar, text="Aggiungi suoneria...", command=self.add_rings).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Rimuovi", command=self.del_ring).pack(side="left", padx=6)
        ttk.Button(bar, text="Rigenera tutte", command=self.regen_rings).pack(side="left", padx=6)
        ttk.Label(tab, foreground="#555", wraplength=860, text=(
            "Scegli file .wav (o mp3/ogg/m4a/flac se hai ffmpeg installato): vengono convertiti nel formato del "
            "telefono (8 kHz, u-law). Le suonerie vengono tagliate a ring_max_sec secondi (ora 5; la documentazione Cisco "
            "parla di 2: se non compare nel menu, abbassa il valore in config.json). Sul 7940: Impostazioni -> Tipo di suoneria, poi scegli la tua. "
            "Dopo aver aggiunto suonerie riavvia il telefono.")).pack(anchor="w", pady=6)

    def add_rings(self):
        paths = filedialog.askopenfilenames(title="Scegli le suonerie", filetypes=[
            ("Audio", "*.wav *.mp3 *.ogg *.m4a *.flac *.aac"), ("Tutti i file", "*.*")])
        CUSTOM_RING.mkdir(parents=True, exist_ok=True)
        for s in paths:
            p = Path(s)
            if p.suffix.lower() != ".wav" and not shutil.which("ffmpeg"):
                messagebox.showwarning("Serve ffmpeg", f"{p.name}: per file non-WAV installa ffmpeg, "
                                       "oppure converti prima il file in .wav.")
                continue
            shutil.copy(p, CUSTOM_RING / p.name)
        build_ringtones()
        self.refresh_rings()

    def del_ring(self):
        name = self.selected(self.rtree)
        if not name:
            return messagebox.showinfo("Seleziona una suoneria", "Scegli prima una suoneria dalla lista.")
        p = CUSTOM_RING / name
        p.unlink(missing_ok=True)
        (TFTP_DIR / f"{safe_name(p.stem)}.raw").unlink(missing_ok=True)
        build_ringtones()
        self.refresh_rings()

    def regen_rings(self):
        build_ringtones()
        self.refresh_rings()

    def refresh_rings(self):
        self.rtree.delete(*self.rtree.get_children())
        if not CUSTOM_RING.is_dir():
            return
        for p in sorted(CUSTOM_RING.iterdir()):
            if p.suffix.lower() not in AUD_EXT:
                continue
            raw = TFTP_DIR / f"{safe_name(p.stem)}.raw"
            ok = raw.exists()
            self.rtree.insert("", "end", iid=p.name, values=(
                p.name, f"{raw.stat().st_size / 8000:.1f} s" if ok else "-", "pronta" if ok else "non convertita"))

    # ---------------------------------------------------------------- tab firmware
    def tab_firmware(self, tab):
        self.fw_label = ttk.Label(tab, wraplength=860, font=("TkDefaultFont", 10, "bold"))
        self.fw_label.pack(anchor="w", pady=(0, 6))
        self.fw_list = tk.Listbox(tab, height=12)
        self.fw_list.pack(fill="both", expand=True)
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=8)
        ttk.Button(bar, text="Importa file / zip...", command=self.import_fw).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Importa cartella...", command=lambda: self.import_fw(True)).pack(side="left", padx=6)
        ttk.Button(bar, text="Apri cartella tftp", command=self.open_tftp).pack(side="left", padx=6)
        ttk.Button(bar, text="Aggiorna", command=self.refresh_fw).pack(side="left", padx=6)
        ttk.Label(tab, foreground="#555", wraplength=860, text=(
            "Se i tuoi 7940 hanno gia' il firmware SIP e funziona, non serve importare nulla: restera' quello. "
            "Per cambiare o installare il firmware SIP importa qui i file P0S3-xx-x-xx.sbn (o .bin) e relativi "
            "file del pacchetto Cisco, anche dentro uno .zip. Il programma li serve ai telefoni e scrive da solo "
            "OS79XX.TXT e SIPDefault.cnf con la versione giusta. I firmware vanno procurati separatamente.")).pack(anchor="w")

    def import_fw(self, folder=False):
        if folder:
            d = filedialog.askdirectory(title="Scegli la cartella del firmware")
            paths = [d] if d else []
        else:
            paths = filedialog.askopenfilenames(title="Scegli i file del firmware (anche zip / tar)")
        if not paths:
            return
        TFTP_DIR.mkdir(exist_ok=True)
        out = []
        for s_ in paths:
            try:
                out += import_firmware(s_)
            except Exception as e:  # noqa
                messagebox.showerror("Errore", f"{Path(s_).name}: {e}")
        self.refresh_fw()
        _, p0s3 = detect_firmware()
        if p0s3:
            messagebox.showinfo("Firmware riconosciuto", f"Copiati {len(out)} file.\n\nFirmware SIP 7940/7960: {p0s3}\n\n"
                                "Ora riavvia il telefono: scarichera' il firmware da solo.")
            return
        sccp = [n for n in out if re.match(r"^P[0O]03", n, re.I)]
        msg = f"Copiati {len(out)} file, ma nessuno e' un firmware SIP per 7940/7960 (nome tipo P0S3-08-12-00.sbn o .bin).\n\n"
        if sccp:
            msg += "ATTENZIONE: questi sembrano firmware SCCP (P003...), che e' quello che il telefono ha gia':\n  " + \
                   ", ".join(sccp[:6]) + "\n\nServono quelli che iniziano con P0S3.\n\n"
        msg += "File copiati: " + (", ".join(out[:12]) or "nessuno") + (" ..." if len(out) > 12 else "")
        messagebox.showwarning("Firmware SIP non riconosciuto", msg)

    def open_tftp(self):
        TFTP_DIR.mkdir(exist_ok=True)
        if os.name == "nt":
            os.startfile(TFTP_DIR)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(TFTP_DIR)])
        else:
            subprocess.Popen(["xdg-open", str(TFTP_DIR)])

    def refresh_fw(self):
        _, p0s3 = detect_firmware()
        names = [q.name for q in TFTP_DIR.iterdir() if q.is_file()] if TFTP_DIR.is_dir() else []
        sccp = [n for n in names if re.match(r"^P[0O]03", n, re.I)]
        if p0s3:
            txt = f"Firmware SIP 7940/7960 trovato: {p0s3} - i telefoni verranno allineati a questa versione."
        elif sccp:
            txt = "Nessun firmware SIP: in tftp/ ci sono solo file SCCP (P003...), che non servono per passare al SIP."
        else:
            txt = "Nessun firmware SIP in tftp/: i telefoni terranno quello che hanno."
        self.fw_label.config(text=txt)
        self.fw_list.delete(0, "end")
        if TFTP_DIR.is_dir():
            for p in sorted(TFTP_DIR.iterdir()):
                if p.is_file() and p.suffix.lower() != ".raw" and p.name.lower() not in ("ringlist.dat", "ringlist.xml"):
                    self.fw_list.insert("end", f"{p.name}    ({p.stat().st_size // 1024} KB)")

    # ---------------------------------------------------------------- tab servizi
    def tab_services(self, tab):
        g = ttk.LabelFrame(tab, text="Funzioni da centralino", padding=8)
        g.pack(fill="x", pady=(0, 8))
        self.moh_var = tk.BooleanVar(value=bool(CFG.get("moh_enabled", True)))
        ttk.Checkbutton(g, text="Musica d'attesa quando metti in attesa / trasferisci una chiamata "
                        "(l'audio passa dal PC)", variable=self.moh_var, command=self.save_services).pack(anchor="w")
        r = ttk.Frame(g)
        r.pack(fill="x", pady=4)
        self.moh_label = ttk.Label(r, text="")
        self.moh_label.pack(side="left")
        self.moh_list = tk.Listbox(g, height=3)
        self.moh_list.pack(fill="x", pady=(4, 0))
        ttk.Button(r, text="Aggiungi musica...", command=self.pick_moh).pack(side="left", padx=8)
        ttk.Button(r, text="Togli il brano selezionato", command=self.del_moh).pack(side="left")
        ttk.Button(r, text="Solo la predefinita", command=self.reset_moh).pack(side="left", padx=8)
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(8, 0))
        self.dir_var = tk.BooleanVar(value=bool(CFG.get("directory_url_enabled", True)))
        ttk.Label(r, text="Interno speciale che elenca gli interni (voce guida + rubrica):").pack(side="left")
        self.dirext_var = tk.StringVar(value=str(CFG.get("directory_ext", "0")))
        ttk.Entry(r, textvariable=self.dirext_var, width=6).pack(side="left", padx=6)
        ttk.Button(r, text="Salva", command=self.save_services).pack(side="left")
        ttk.Checkbutton(g, text="Tasto Directory del telefono mostra la rubrica degli interni", variable=self.dir_var,
                        command=self.save_services).pack(anchor="w", pady=(4, 0))
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(8, 0))
        self.info_var = tk.BooleanVar(value=bool(CFG.get("info_enabled", True)))
        ttk.Checkbutton(r, text="Linee informative a voce:", variable=self.info_var, command=self.save_services).pack(side="left")
        self.info_vars = {}
        for k, label in (("news", "notizie"), ("weather", "meteo"), ("time", "ora e data"), ("music", "musica")):
            ttk.Label(r, text="   " + label).pack(side="left")
            v = self.info_vars[k] = tk.StringVar(value=str(info_exts().get(k, "")))
            ttk.Entry(r, textvariable=v, width=5).pack(side="left", padx=4)
        ttk.Button(r, text="Salva", command=self.save_services).pack(side="left", padx=8)
        self.imusic_var = tk.BooleanVar(value=bool(CFG.get("info_music", True)))
        ttk.Checkbutton(g, text="Musica di sottofondo durante le letture (usa la musica d'attesa)",
                        variable=self.imusic_var, command=self.save_services).pack(anchor="w", pady=(4, 0))
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(8, 0))
        ttk.Label(r, text="Voce Piper (facoltativa, es. it_IT-paola-medium; vuoto = voce di Windows):").pack(side="left")
        self.piper_var = tk.StringVar(value=str(CFG.get("piper_model", "")))
        ttk.Entry(r, textvariable=self.piper_var, width=26).pack(side="left", padx=6)
        ttk.Button(r, text="Salva", command=self.save_services).pack(side="left")
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(6, 0))
        ttk.Label(r, text="Velocita' voce (0.7 lenta - 1.3 veloce):").pack(side="left")
        self.vspeed_var = tk.StringVar(value=str(CFG.get("voice_speed", 0.95)))
        ttk.Entry(r, textvariable=self.vspeed_var, width=6).pack(side="left", padx=6)
        ttk.Label(r, text="Pausa tra le frasi (s):").pack(side="left", padx=(10, 0))
        self.vpause_var = tk.StringVar(value=str(CFG.get("voice_pause", 0.35)))
        ttk.Entry(r, textvariable=self.vpause_var, width=6).pack(side="left", padx=6)
        self.vpol_var = tk.BooleanVar(value=bool(CFG.get("voice_polish", True)))
        ttk.Checkbutton(r, text="Voce piu' chiara al telefono", variable=self.vpol_var).pack(side="left", padx=10)
        ttk.Button(r, text="Salva", command=self.save_services).pack(side="left")

        gs = ttk.LabelFrame(tab, text="Tasto Servizi del telefono (rubrica, meteo, notizie)", padding=8)
        gs.pack(fill="x", pady=(0, 8))
        r = ttk.Frame(gs)
        r.pack(fill="x")
        self.svc_var = tk.BooleanVar(value=bool(CFG.get("services_enabled", True)))
        ttk.Checkbutton(r, text="Attivo", variable=self.svc_var, command=self.save_services).pack(side="left")
        ttk.Label(r, text="   Citta' per il meteo:").pack(side="left")
        self.city_var = tk.StringVar(value=str(CFG.get("weather_city", "Roma")))
        ttk.Entry(r, textvariable=self.city_var, width=18).pack(side="left", padx=6)
        ttk.Button(r, text="Salva", command=self.save_services).pack(side="left")
        ttk.Label(gs, text="Feed RSS delle notizie (una riga per feed:  Nome | indirizzo):").pack(anchor="w", pady=(6, 0))
        self.feeds_text = tk.Text(gs, height=3, width=90)
        self.feeds_text.pack(fill="x")
        self.feeds_text.insert("1.0", "\n".join(f"{f.get('name', '')} | {f['url']}" for f in feeds()))

        g2 = ttk.LabelFrame(tab, text="Immagine a telefono inattivo (133x65, 4 livelli di grigio)", padding=8)
        g2.pack(fill="both", expand=True, pady=(0, 8))
        self.idle_list = tk.Listbox(g2, height=4)
        self.idle_list.pack(fill="both", expand=True)
        r = ttk.Frame(g2)
        r.pack(fill="x", pady=4)
        ttk.Button(r, text="Aggiungi immagine...", command=self.add_idle).pack(side="left", padx=(0, 6))
        ttk.Button(r, text="Rimuovi", command=self.del_idle).pack(side="left", padx=6)
        ttk.Label(r, text="   Dopo").pack(side="left")
        self.idle_to = tk.StringVar(value=str(CFG.get("idle_timeout", 60)))
        ttk.Entry(r, textvariable=self.idle_to, width=5).pack(side="left", padx=4)
        ttk.Label(r, text="secondi").pack(side="left")
        self.idle_inv = tk.BooleanVar(value=bool(CFG.get("idle_invert", False)))
        ttk.Checkbutton(r, text="Inverti colori", variable=self.idle_inv, command=self.save_services).pack(side="left", padx=10)
        ttk.Button(r, text="Salva", command=self.save_services).pack(side="left")
        ttk.Label(g2, foreground="#555", wraplength=860, text=(
            "Se aggiungi piu' immagini ruotano. Servono il pacchetto Pillow (pip install pillow) e il riavvio dei telefoni "
            "dopo il primo salvataggio. Sul 7940 l'immagine compare quando il telefono e' inattivo.")).pack(anchor="w")

        g3 = ttk.LabelFrame(tab, text="Esecuzione in background", padding=8)
        g3.pack(fill="x")
        ttk.Label(g3, wraplength=860, text=(
            "Il server puo' girare senza finestra e partire da solo all'accesso a Windows. Questa finestra serve "
            "poi solo per gestire telefoni e impostazioni (basta riaprire il programma).")).pack(anchor="w")
        r = ttk.Frame(g3)
        r.pack(fill="x", pady=4)
        ttk.Button(r, text="Avvia in background all'accesso", command=self.bg_install).pack(side="left", padx=(0, 6))
        ttk.Button(r, text="Rimuovi avvio automatico", command=self.bg_remove).pack(side="left", padx=6)
        ttk.Button(r, text="Apri file di log", command=self.open_logfile).pack(side="left", padx=6)

    def refresh_services(self):
        mf = [p.name for p in CUSTOM_MOH.iterdir() if p.suffix.lower() in AUD_EXT] if CUSTOM_MOH.is_dir() else []
        self.moh_label.config(text=("Musiche (ne sceglie una a caso ogni volta): %d" % len(mf)) if mf else
                              "Musica: predefinita (aggiungi i tuoi brani per averne piu' di uno)")
        self.moh_list.delete(0, "end")
        for n_ in sorted(mf):
            self.moh_list.insert("end", n_)
        self.idle_list.delete(0, "end")
        for p in idle_images():
            self.idle_list.insert("end", p.name)

    def save_services(self):
        ext = self.dirext_var.get().strip()
        to = self.idle_to.get().strip()
        if ext and not ext.isdigit() or not to.isdigit():
            return messagebox.showerror("Valore non valido", "Interno e secondi devono essere numeri.")
        iex = {k: v.get().strip() for k, v in self.info_vars.items()}
        if any(v and not v.isdigit() for v in iex.values()):
            return messagebox.showerror("Valore non valido", "Gli interni delle linee informative devono essere numeri.")
        fl = []
        for ln in self.feeds_text.get("1.0", "end").splitlines():
            if "|" in ln:
                n, u = ln.split("|", 1)
            else:
                n, u = "", ln
            if u.strip().startswith("http"):
                fl.append({"name": n.strip() or u.strip().split("/")[2], "url": u.strip()})
        with CFG_LOCK:
            CFG.update(services_enabled=self.svc_var.get(), weather_city=self.city_var.get().strip(), news_feeds=fl)
            CFG.update(info_enabled=self.info_var.get(), info_exts=iex, piper_model=self.piper_var.get().strip(),
                       info_music=self.imusic_var.get(), voice_polish=self.vpol_var.get())
            for k, var, lo, hi, dflt in (("voice_speed", self.vspeed_var, 0.5, 1.6, 0.95),
                                         ("voice_pause", self.vpause_var, 0.0, 2.0, 0.35)):
                try:
                    CFG[k] = max(lo, min(hi, float(var.get().replace(",", "."))))
                except ValueError:
                    CFG[k] = dflt
            CFG.update(moh_enabled=self.moh_var.get(), directory_url_enabled=self.dir_var.get(), directory_ext=ext,
                       idle_timeout=int(to), idle_invert=self.idle_inv.get())
            save_cfg()
        log.info("Impostazioni dei servizi salvate (riavvia i telefoni se hai cambiato immagine o rubrica)")

    def pick_moh(self):
        fs = filedialog.askopenfilenames(title="Musica d'attesa (puoi sceglierne piu' di una)",
                                         filetypes=[("Audio", "*.wav *.mp3 *.ogg *.m4a *.flac *.aac")])
        if not fs:
            return
        CUSTOM_MOH.mkdir(parents=True, exist_ok=True)
        skipped = []
        for f in fs:
            src = Path(f)
            if src.suffix.lower() != ".wav" and not shutil.which("ffmpeg"):
                skipped.append(src.name)
                continue
            shutil.copy(src, CUSTOM_MOH / src.name)
        if skipped:
            messagebox.showwarning("Serve ffmpeg", "Questi file non sono WAV e serve ffmpeg per usarli:\n" + "\n".join(skipped))
        self.refresh_services()

    def del_moh(self):
        sel = self.moh_list.curselection()
        if sel:
            (CUSTOM_MOH / self.moh_list.get(sel[0])).unlink(missing_ok=True)
            self.refresh_services()

    def reset_moh(self):
        if CUSTOM_MOH.is_dir():
            for old in CUSTOM_MOH.iterdir():
                old.unlink()
        self.refresh_services()

    softphone = None          # telefono SIP nel programma (SoftPhone), attivo solo con il server acceso

    def tab_softphone(self, tab):
        cfg = {**DEFAULTS["softphone"], **(CFG.get("softphone") or {})}
        g = ttk.LabelFrame(tab, text="Telefono nel programma (come MicroSIP)", padding=8)
        g.pack(fill="x", pady=(0, 6))
        ttk.Label(g, wraplength=860, text=(
            "Usa il PC come un telefono: si registra al server come un interno (es. 110), chiama, riceve, mette in attesa e manda i "
            "toni. Funziona con tutti i numeri del centralino (interni, 7+interno per l'interfono, 9+numero per la linea esterna, "
            "81-84 per i servizi). Meglio con le cuffie: con casse e microfono si sente l'eco. Serve:  pip install sounddevice numpy")).pack(anchor="w")
        r = ttk.Frame(g)
        r.pack(fill="x", pady=4)
        self.sp_on = tk.BooleanVar(value=bool(cfg["enabled"]))
        ttk.Checkbutton(r, text="Attivo", variable=self.sp_on).pack(side="left")
        ttk.Label(r, text="   Interno:").pack(side="left")
        self.sp_ext = tk.StringVar(value=str(cfg["ext"]))
        ttk.Entry(r, textvariable=self.sp_ext, width=6).pack(side="left", padx=4)
        ttk.Label(r, text="Password (solo se il server la chiede):").pack(side="left", padx=(10, 0))
        self.sp_pw = tk.StringVar(value=str(cfg["password"]))
        ttk.Entry(r, textvariable=self.sp_pw, width=12, show="*").pack(side="left", padx=4)
        r = ttk.Frame(g)
        r.pack(fill="x", pady=2)
        ins, outs = AudioIO.devices()
        ttk.Label(r, text="Microfono:").pack(side="left")
        self.sp_in = tk.StringVar(value=cfg["in_dev"] or "(predefinito)")
        ttk.Combobox(r, textvariable=self.sp_in, values=["(predefinito)"] + ins, width=34).pack(side="left", padx=4)
        ttk.Label(r, text="Altoparlanti:").pack(side="left", padx=(10, 0))
        self.sp_out = tk.StringVar(value=cfg["out_dev"] or "(predefinito)")
        ttk.Combobox(r, textvariable=self.sp_out, values=["(predefinito)"] + outs, width=34).pack(side="left", padx=4)
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(6, 0))
        ttk.Button(r, text="Salva", command=self.sp_save).pack(side="left")
        self.sp_status = ttk.Label(r, text="  Stato: -")
        self.sp_status.pack(side="left", padx=10)

        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True)
        left = ttk.LabelFrame(body, text="Chiama", padding=8)
        left.pack(side="left", fill="y", padx=(0, 8))
        self.sp_num = tk.StringVar(value="")
        e = ttk.Entry(left, textvariable=self.sp_num, width=22, font=("TkDefaultFont", 14))
        e.pack(pady=(0, 6))
        e.bind("<Return>", lambda ev: self.sp_call())
        pad = ttk.Frame(left)
        pad.pack()
        for i, k in enumerate("123456789*0#"):
            ttk.Button(pad, text=k, width=5, command=lambda k=k: self.sp_key(k)).grid(row=i // 3, column=i % 3, padx=2, pady=2)
        b = ttk.Frame(left)
        b.pack(fill="x", pady=(8, 0))
        self.sp_btn_call = ttk.Button(b, text="Chiama", command=self.sp_call)
        self.sp_btn_call.pack(side="left", padx=2)
        self.sp_btn_hang = ttk.Button(b, text="Riaggancia", command=lambda: self.softphone and self.softphone.hangup())
        self.sp_btn_hang.pack(side="left", padx=2)
        b = ttk.Frame(left)
        b.pack(fill="x", pady=4)
        self.sp_btn_ans = ttk.Button(b, text="Rispondi", command=lambda: self.softphone and self.softphone.answer())
        self.sp_btn_ans.pack(side="left", padx=2)
        self.sp_btn_rej = ttk.Button(b, text="Rifiuta", command=lambda: self.softphone and self.softphone.reject())
        self.sp_btn_rej.pack(side="left", padx=2)
        b = ttk.Frame(left)
        b.pack(fill="x")
        self.sp_hold = tk.BooleanVar(value=False)
        ttk.Checkbutton(b, text="Attesa", variable=self.sp_hold, command=lambda: self.softphone and self.softphone.set_hold(self.sp_hold.get())).pack(side="left", padx=2)
        self.sp_mute = tk.BooleanVar(value=False)
        ttk.Checkbutton(b, text="Muto", variable=self.sp_mute, command=lambda: self.softphone and self.softphone.set_mute(self.sp_mute.get())).pack(side="left", padx=6)
        self.sp_state = ttk.Label(left, text="Pronto", font=("TkDefaultFont", 11, "bold"), wraplength=250)
        self.sp_state.pack(anchor="w", pady=(10, 0))
        self.sp_timer = ttk.Label(left, text="")
        self.sp_timer.pack(anchor="w")

        right = ttk.LabelFrame(body, text="Interni registrati (doppio clic per chiamare)", padding=6)
        right.pack(side="left", fill="both", expand=True)
        self.sp_tree = ttk.Treeview(right, columns=("ext", "name", "st"), show="headings", height=10)
        for c, t, w in (("ext", "Interno", 80), ("name", "Nome", 200), ("st", "Stato", 160)):
            self.sp_tree.heading(c, text=t)
            self.sp_tree.column(c, width=w, anchor="w")
        self.sp_tree.pack(fill="both", expand=True)
        self.sp_tree.bind("<Double-1>", self.sp_tree_call)
        self.sp_last = 0
        self.after(300, self.sp_poll)

    def sp_save(self):
        ext = self.sp_ext.get().strip()
        if not ext.isdigit():
            return messagebox.showerror("Interno non valido", "L'interno deve essere solo numerico (es. 110).")
        if ext in {str(ph.get("ext")) for ph in CFG.get("phones", {}).values()}:
            return messagebox.showerror("Interno in uso", "Questo interno e' gia' di un telefono. Scegline un altro (es. 110).")
        with CFG_LOCK:
            CFG["softphone"] = {"enabled": self.sp_on.get(), "ext": ext, "password": self.sp_pw.get(),
                                "in_dev": "" if self.sp_in.get().startswith("(") else self.sp_in.get(),
                                "out_dev": "" if self.sp_out.get().startswith("(") else self.sp_out.get()}
            save_cfg()
        self.sp_stop(sync=True)                          # lo riavvia sp_manage con le nuove impostazioni
        log.info("Telefono nel programma: %s, interno %s", "attivo" if self.sp_on.get() else "spento", ext)

    def sp_server_ip(self):
        ip = self.ip_var.get().strip() if hasattr(self, "ip_var") else ""
        return ip if IP_RE.match(ip) else detect_ip()

    def sp_manage(self):
        cfg = {**DEFAULTS["softphone"], **(CFG.get("softphone") or {})}
        want = bool(cfg["enabled"]) and bool(self.servers or self.managed is not None)
        if want and self.softphone is None:
            sp = SoftPhone(cfg["ext"], cfg["password"], server_ip=self.sp_server_ip(), server_port=5060)
            sp.in_dev, sp.out_dev = cfg["in_dev"] or None, cfg["out_dev"] or None
            try:
                sp.start()
                self.softphone = sp
            except OSError as e:
                log.warning("Telefono nel programma non avviato: %s", e)
        elif not want and self.softphone is not None:
            self.sp_stop()

    def sp_stop(self, sync=False):
        sp, self.softphone = self.softphone, None
        if sp:
            if sync:
                sp.stop()
            else:
                threading.Thread(target=sp.stop, daemon=True).start()

    def sp_key(self, k):
        sp = self.softphone
        if sp and sp.state == "active":
            sp.send_dtmf(k)
        else:
            self.sp_num.set(self.sp_num.get() + k)

    def sp_call(self):
        sp = self.softphone
        if not sp:
            return messagebox.showinfo("Telefono", "Spunta 'Attivo', premi Salva e avvia il server.")
        if not sp.call_to(self.sp_num.get().strip()):
            self.sp_state.config(text="Non posso chiamare ora")

    def sp_tree_call(self, ev):
        sel = self.sp_tree.selection()
        if sel and self.softphone:
            self.sp_num.set(sel[0])
            self.sp_call()

    def sp_poll(self):
        sp = self.softphone
        try:
            if sp:
                while True:
                    try:
                        kind, text = sp.events.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "incoming":
                        self.sp_state.config(text=f"Chiamata in arrivo da {text}")
                        try:
                            self.deiconify()
                            self.lift()
                        except Exception:  # noqa
                            pass
                    elif kind == "ended":
                        self.sp_state.config(text=text or "Pronto")
                        self.sp_hold.set(False)
                    else:
                        self.sp_state.config(text=text)
                st = sp.state
                if st == "incoming" and time.time() - self.sp_last > 1.5:
                    self.sp_last = time.time()
                    self.bell()
                self.sp_btn_call.state(["!disabled"] if st == "idle" else ["disabled"])
                self.sp_btn_hang.state(["!disabled"] if st != "idle" else ["disabled"])
                self.sp_btn_ans.state(["!disabled"] if st == "incoming" else ["disabled"])
                self.sp_btn_rej.state(["!disabled"] if st == "incoming" else ["disabled"])
                self.sp_timer.config(text=("Durata %d:%02d" % divmod(int(time.monotonic() - sp.t_answer), 60)) if sp.t_answer else "")
                self.sp_status.config(text="  Stato: " + ("REGISTRATO - " if sp.registered else "non registrato - ") + sp.status,
                                      foreground="#1b7f2a" if sp.registered else "#b00020")
            else:
                self.sp_status.config(text="  Stato: spento (spunta 'Attivo', Salva e avvia il server)", foreground="#555")
            reg = self.sip.reg if self.sip else (self.managed or {})
            with CFG_LOCK:
                names = {ph["ext"]: ph["name"] for ph in CFG["phones"].values()}
            for e in reg:
                names.setdefault(e, "")
            self.sp_tree.delete(*self.sp_tree.get_children())
            for e in sorted(names):
                r = reg.get(e)
                if r and r["exp"] > time.time() and (not sp or e != sp.ext):
                    self.sp_tree.insert("", "end", iid=e, values=(e, names[e], f"● registrato ({r['addr'][0]})"))
        except Exception as e:  # noqa
            crash_note(f"sp_poll: {e}")
        self.after(300, self.sp_poll)

    def tab_intercom(self, tab):
        g = ttk.LabelFrame(tab, text="Interfono (risposta automatica in vivavoce)", padding=8)
        g.pack(fill="x", pady=(0, 8))
        ttk.Label(g, wraplength=860, text=(
            "Dal telefono componi PREFISSO + interno (es. 7 102): il telefono chiamato non squilla ma risponde da solo in vivavoce, "
            "come un citofono. Dopo aver salvato riavvia i telefoni, cosi' leggono la nuova configurazione.")).pack(anchor="w")
        self.ic_on = tk.BooleanVar(value=bool(CFG.get("intercom_enabled", True)))
        ttk.Checkbutton(g, text="Interfono attivo", variable=self.ic_on).pack(anchor="w", pady=(8, 2))
        r = ttk.Frame(g)
        r.pack(fill="x", pady=4)
        ttk.Label(r, text="Prefisso da comporre:").pack(side="left")
        self.ic_prefix = tk.StringVar(value=str(CFG.get("intercom_prefix", "7")))
        ttk.Entry(r, textvariable=self.ic_prefix, width=6).pack(side="left", padx=8)
        self.ic_auto = tk.BooleanVar(value=bool(CFG.get("intercom_autoanswer_cfg", False)))
        ttk.Checkbutton(g, text="Risposta automatica sui telefoni (auto_answer): l'interfono funziona, ma i telefoni rispondono da soli "
                        "ANCHE alle chiamate normali. Tienila spenta per avere le chiamate che squillano", variable=self.ic_auto).pack(anchor="w", pady=2)
        r = ttk.Frame(g)
        r.pack(fill="x", pady=4)
        self.pg_on = tk.BooleanVar(value=bool(CFG.get("page_all_enabled", True)))
        ttk.Checkbutton(r, text="Annuncio a tutti: componi il numero", variable=self.pg_on).pack(side="left")
        self.pg_code = tk.StringVar(value=str(CFG.get("page_all_code", "700")))
        ttk.Entry(r, textvariable=self.pg_code, width=6).pack(side="left", padx=6)
        self.pg_chime = tk.BooleanVar(value=bool(CFG.get("page_all_chime", True)))
        ttk.Checkbutton(r, text="con jingle:", variable=self.pg_chime).pack(side="left", padx=10)
        cur = CFG.get("page_all_jingle", "tre_note")
        self.pg_jingle = tk.StringVar(value=JINGLES.get(cur, JINGLES["tre_note"]))
        ttk.Combobox(r, textvariable=self.pg_jingle, values=list(JINGLES.values()), state="readonly", width=30).pack(side="left")
        ttk.Button(r, text="Scegli file...", command=self.pg_pick).pack(side="left", padx=4)
        ttk.Button(r, text="Ascolta", command=self.pg_listen).pack(side="left")
        ttk.Label(g, foreground="#555", wraplength=860, text=(
            "Chi compone questo numero parla in vivavoce su tutti gli altri telefoni (sulla linea interfono, se c'e', "
            "altrimenti sulla linea 1). Si sente in una sola direzione, come un altoparlante.")).pack(anchor="w")
        ttk.Button(g, text="Salva", command=self.save_intercom).pack(anchor="w", pady=(8, 0))
        self.ic_lbl = ttk.Label(g, text="")
        self.ic_lbl.pack(anchor="w", pady=4)

    def pg_kind(self):
        return next((k for k, v in JINGLES.items() if v == self.pg_jingle.get()), "tre_note")

    def pg_pick(self):
        f = filedialog.askopenfilename(title="Jingle (WAV, MP3...)", filetypes=[("Audio", "*.wav *.mp3 *.ogg *.flac *.m4a"), ("Tutti", "*.*")])
        if not f:
            return
        CUSTOM_JINGLE.mkdir(parents=True, exist_ok=True)
        dst = CUSTOM_JINGLE / Path(f).name
        try:
            shutil.copyfile(f, dst)
            load_pcm8k(dst, 8)
        except Exception as e:  # noqa
            return messagebox.showerror("File non utilizzabile", str(e))
        with CFG_LOCK:
            CFG["page_all_file"] = str(dst)
        self.pg_jingle.set(JINGLES["file"])
        self.ic_lbl.config(text=f"Jingle scelto: {dst.name} (usa i primi 8 secondi). Premi Salva.")

    def pg_listen(self):
        import wave
        try:
            smp = chime_samples(self.pg_kind())
            tmp = Path(tempfile.gettempdir()) / "jingle_prova.wav"
            with wave.open(str(tmp), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(struct.pack("<%dh" % len(smp), *[max(-32768, min(32767, int(v))) for v in smp]))
            import winsound
            winsound.PlaySound(str(tmp), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except ImportError:
            messagebox.showinfo("Ascolta", "L'anteprima audio funziona solo su Windows. Prova componendo il numero dell'annuncio.")
        except Exception as e:  # noqa
            messagebox.showerror("Ascolta", str(e))

    def save_intercom(self):
        pf = self.ic_prefix.get().strip()
        if not pf.isdigit():
            return messagebox.showerror("Prefisso non valido", "Il prefisso deve essere composto solo da cifre (es. 7).")
        busy = [str(CFG.get("voicemail_ext", "90")), str(trunk_cfg()["prefix"])] + [str(v) for v in CFG.get("info_exts", {}).values()]
        exts = [str(ph.get("ext", "")) for ph in CFG.get("phones", {}).values()]
        if any(b == pf or b.startswith(pf) for b in busy) or any(e.startswith(pf) for e in exts):
            return messagebox.showerror("Prefisso in conflitto", "Il prefisso coincide con un interno, un numero di servizio "
                                        "o il prefisso della linea esterna. Scegline un altro.")
        code = self.pg_code.get().strip()
        if not code.isdigit() or code in exts or code in busy:
            return messagebox.showerror("Numero non valido", "Il numero dell'annuncio deve essere composto da sole cifre e non coincidere con un interno o un servizio.")
        with CFG_LOCK:
            CFG.update(intercom_enabled=self.ic_on.get(), intercom_prefix=pf, intercom_autoanswer_cfg=self.ic_auto.get(),
                       page_all_enabled=self.pg_on.get(), page_all_code=code, page_all_chime=self.pg_chime.get(),
                       page_all_jingle=self.pg_kind())
            save_cfg()
        self.ic_lbl.config(text=f"Salvato. Esempio: componi {pf}102 per chiamare il 102 in vivavoce. Riavvia i telefoni.")
        log.info("Interfono: %s, prefisso %s", "attivo" if self.ic_on.get() else "spento", pf)

    def tab_logo(self, tab):
        gl = ttk.LabelFrame(tab, text="Logo della schermata iniziale (al posto del logo Cisco)", padding=8)
        gl.pack(fill="x", pady=(0, 8))
        ttk.Label(gl, wraplength=860, text=(
            "Sostituisce il disegno Cisco che resta sullo schermo quando esci dai menu. Scegli un'immagine: viene convertita da sola "
            "in BMP a 256 grigi, 90x56 pixel (meglio logo o scritte semplici, bianco = trasparente). Poi riavvia il telefono.")).pack(anchor="w")
        r = ttk.Frame(gl)
        r.pack(fill="x", pady=4)
        ttk.Button(r, text="Scegli immagine...", command=self.set_logo).pack(side="left", padx=(0, 6))
        ttk.Button(r, text="Ripristina logo Cisco", command=self.reset_logo).pack(side="left", padx=6)
        ttk.Button(r, text="Anteprima", command=self.preview_logo).pack(side="left", padx=6)
        self.logo_inv = tk.BooleanVar(value=bool(CFG.get("logo_invert", False)))
        ttk.Checkbutton(r, text="Inverti colori", variable=self.logo_inv, command=self.save_logo_opts).pack(side="left", padx=10)
        self.logo_two = tk.BooleanVar(value=int(CFG.get("logo_levels", 4)) == 2)
        ttk.Checkbutton(r, text="Solo bianco/nero", variable=self.logo_two, command=self.save_logo_opts).pack(side="left", padx=6)
        r2 = ttk.Frame(gl)
        r2.pack(fill="x", pady=4)
        ttk.Button(r2, text="Logo di prova (cornice nera + TEST)", command=self.test_logo).pack(side="left", padx=(0, 10))
        ttk.Label(r2, text="Formato BMP:").pack(side="left")
        self.logo_fmt = tk.StringVar(value={"4": "4 bit", "24": "24 bit"}.get(str(CFG.get("logo_fmt", "8")), "8 bit (256 grigi)"))
        cb = ttk.Combobox(r2, textvariable=self.logo_fmt, values=["8 bit (256 grigi)", "4 bit", "24 bit"], width=18, state="readonly")
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.save_logo_opts())
        self.logo_lbl = ttk.Label(gl, text="")
        self.logo_lbl.pack(anchor="w")
        self.refresh_logo_label()

    def refresh_logo_label(self):
        f = logo_images()
        self.logo_lbl.config(text=("Logo attuale: " + f[0].name) if f else "Logo attuale: quello Cisco predefinito")

    def set_logo(self):
        p = filedialog.askopenfilename(title="Immagine del logo", filetypes=[("Immagini", "*.png *.jpg *.jpeg *.bmp *.gif")])
        if not p:
            return
        CUSTOM_LOGO.mkdir(parents=True, exist_ok=True)
        for old in CUSTOM_LOGO.iterdir():
            old.unlink()
        shutil.copy(p, CUSTOM_LOGO / Path(p).name)
        self.refresh_logo_label()
        log.info("Logo impostato: %s (salvato in %s). Riavvia il telefono (scheda Telefoni) per vederlo.", Path(p).name, CUSTOM_LOGO)

    def test_logo(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            return messagebox.showerror("Serve Pillow", "Installa Pillow:  pip install pillow")
        im = Image.new("RGB", (180, 112), "white")
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, 179, 111), outline="black", width=6)
        d.line((6, 6, 173, 105), fill="black", width=5)
        d.rectangle((60, 44, 120, 68), fill="white")
        d.text((72, 50), "TEST", fill="black")
        CUSTOM_LOGO.mkdir(parents=True, exist_ok=True)
        for old in CUSTOM_LOGO.iterdir():
            old.unlink()
        im.save(CUSTOM_LOGO / "prova.png")
        self.refresh_logo_label()
        log.info("Logo di prova creato (cornice nera con diagonale). Riavvia il telefono.")

    def reset_logo(self):
        if CUSTOM_LOGO.is_dir():
            for old in CUSTOM_LOGO.iterdir():
                old.unlink()
        self.refresh_logo_label()
        log.info("Logo Cisco ripristinato. Riavvia il telefono.")

    def save_logo_opts(self):
        with CFG_LOCK:
            fm = self.logo_fmt.get()
            CFG.update(logo_invert=self.logo_inv.get(), logo_levels=2 if self.logo_two.get() else 4,
                       logo_fmt="24" if fm.startswith("24") else "4" if fm.startswith("4") else "8")
            save_cfg()

    def preview_logo(self):
        f = logo_images()
        if not f:
            return messagebox.showinfo("Anteprima", "Nessun logo scelto.")
        try:
            import io
            from PIL import Image, ImageTk
            im = Image.open(io.BytesIO(image_to_logo_bmp(f[0]))).convert("L")
            w = tk.Toplevel(self)
            w.title("Anteprima logo (ingrandita 4x)")
            ph = ImageTk.PhotoImage(im.resize((im.width * 4, im.height * 4), Image.NEAREST))
            lb = tk.Label(w, image=ph)
            lb.image = ph
            lb.pack(padx=10, pady=10)
        except Exception as e:  # noqa
            messagebox.showerror("Anteprima", str(e))

    def add_idle(self):
        paths = filedialog.askopenfilenames(title="Immagini", filetypes=[("Immagini", "*.png *.jpg *.jpeg *.bmp *.gif")])
        CUSTOM_IDLE.mkdir(parents=True, exist_ok=True)
        for s_ in paths:
            shutil.copy(s_, CUSTOM_IDLE / Path(s_).name)
        self.refresh_services()

    def del_idle(self):
        sel = self.idle_list.curselection()
        if sel:
            (CUSTOM_IDLE / self.idle_list.get(sel[0])).unlink(missing_ok=True)
            self.refresh_services()

    def bg_install(self):
        if self.servers and not messagebox.askyesno(
                "Passare al background", "Ferma il server di questa finestra e avvialo in background?"):
            return
        ok, msg = install_background()
        if ok:
            if self.servers:
                self.stop()
            time.sleep(0.5)
            ok2, m2 = start_background_now()
            msg += "\n" + ("Server avviato in background." if ok2 else "Avvialo con il prossimo accesso (" + m2 + ")")
            self.after(4000, self.start)
        (messagebox.showinfo if ok else messagebox.showerror)("Background", msg)

    def bg_remove(self):
        ok, msg = remove_background()
        self.managed = None
        (messagebox.showinfo if ok else messagebox.showwarning)("Background", msg)
        self.after(1500, self.start)

    def open_logfile(self):
        try:
            if os.name == "nt":
                os.startfile(LOG_PATH)  # noqa
            else:
                subprocess.Popen(["xdg-open", str(LOG_PATH)])
        except Exception as e:  # noqa
            messagebox.showinfo("File di log", str(LOG_PATH) + f"\n{e}")

    # ---------------------------------------------------------------- tab messaggi (segreteria)
    def tab_messages(self, tab):
        g = ttk.LabelFrame(tab, text="Segreteria telefonica", padding=8)
        g.pack(fill="x", pady=(0, 8))
        ttk.Label(g, wraplength=860, text=(
            "Se un interno non risponde, e' occupato o e' spento, risponde la segreteria e registra il messaggio. "
            "Sul telefono si accende la spia dei messaggi e il tasto Messages (compone il numero qui sotto) li riascolta. "
            "Dopo aver cambiato il numero riavvia i telefoni.")).pack(anchor="w")
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(6, 0))
        self.vm_on = tk.BooleanVar(value=bool(CFG.get("voicemail_enabled", True)))
        ttk.Checkbutton(r, text="Segreteria attiva", variable=self.vm_on).pack(side="left")
        self.vm_ext = tk.StringVar(value=str(CFG.get("voicemail_ext", "90")))
        ttk.Label(r, text="   Numero tasto Messages:").pack(side="left")
        ttk.Entry(r, textvariable=self.vm_ext, width=5).pack(side="left", padx=4)
        self.vm_to = tk.StringVar(value=str(CFG.get("voicemail_timeout", 25)))
        ttk.Label(r, text="   Squilli prima della segreteria (secondi):").pack(side="left")
        ttk.Entry(r, textvariable=self.vm_to, width=4).pack(side="left", padx=4)
        self.vm_mx = tk.StringVar(value=str(CFG.get("voicemail_max", 90)))
        ttk.Label(r, text="   Durata massima (s):").pack(side="left")
        ttk.Entry(r, textvariable=self.vm_mx, width=4).pack(side="left", padx=4)
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(6, 0))
        ttk.Label(r, text="Saluto (vuoto = \"Ha raggiunto la segreteria dell'interno ...\"):").pack(side="left")
        self.vm_gr = tk.StringVar(value=str(CFG.get("voicemail_greeting", "")))
        ttk.Entry(r, textvariable=self.vm_gr, width=60).pack(side="left", padx=6, fill="x", expand=True)
        ttk.Button(r, text="Salva", command=self.save_messages).pack(side="left")
        self.mtree = ttk.Treeview(tab, columns=("ext", "when", "frm", "dur", "st"), show="headings", height=9)
        for c, t, w in (("ext", "Per interno", 90), ("when", "Data e ora", 160), ("frm", "Da", 120),
                        ("dur", "Durata", 80), ("st", "Stato", 120)):
            self.mtree.heading(c, text=t)
            self.mtree.column(c, width=w, anchor="w")
        self.mtree.pack(fill="both", expand=True)
        r = ttk.Frame(tab)
        r.pack(fill="x", pady=8)
        ttk.Button(r, text="Ascolta", command=self.play_message).pack(side="left", padx=(0, 6))
        ttk.Button(r, text="Elimina", command=self.del_message).pack(side="left", padx=6)
        ttk.Button(r, text="Aggiorna", command=self.refresh_messages).pack(side="left", padx=6)
        ttk.Button(r, text="Apri la cartella", command=self.open_vmdir).pack(side="left", padx=6)

    def tab_trunk(self, tab):
        t = trunk_cfg()
        g = ttk.LabelFrame(tab, text="Linea esterna (account SIP di un provider)", padding=8)
        g.pack(fill="x", pady=(0, 8))
        ttk.Label(g, wraplength=860, text=(
            "Inserisci i dati che ti da' il provider (Ehiweb, Messagenet, Zadarma, Telnyx...). Il server si registra al provider: "
            "dai telefoni componi PREFISSO + numero (es. 9 0805551234) per chiamare fuori; le chiamate in arrivo sul tuo numero "
            "suonano sull'interno indicato. Attenzione: la password resta in chiaro in config.json.")).pack(anchor="w")
        self.tr_vars = {}
        self.tr_on = tk.BooleanVar(value=bool(t.get("enabled")))
        ttk.Checkbutton(g, text="Linea esterna attiva", variable=self.tr_on).pack(anchor="w", pady=(6, 2))
        grid = ttk.Frame(g)
        grid.pack(fill="x")
        fields = [("server", "Server / registrar (es. sip.messagenet.it)"), ("port", "Porta"), ("user", "Utente SIP"),
                  ("auth_user", "Utente per autenticazione (se diverso)"), ("password", "Password"), ("realm", "Dominio / realm (se diverso dal server)"),
                  ("number", "Il tuo numero (mostrato a chi chiami)"), ("prefix", "Prefisso per uscire"), ("expires", "Rinnovo registrazione (s)"),
                  ("inbound", "Interni che squillano in arrivo (primo registrato)")]
        for i, (k, lab) in enumerate(fields):
            ttk.Label(grid, text=lab + ":").grid(row=i, column=0, sticky="w", pady=2)
            raw = CFG.get("trunk", {}).get(k, DEFAULTS["trunk"].get(k, ""))
            v = tk.StringVar(value=str(raw if raw is not None else ""))
            self.tr_vars[k] = v
            ttk.Entry(grid, textvariable=v, width=44, show="*" if k == "password" else "").grid(row=i, column=1, sticky="w", padx=8)
        r = ttk.Frame(g)
        r.pack(fill="x", pady=(8, 0))
        ttk.Button(r, text="Salva", command=self.save_trunk).pack(side="left")
        self.tr_status = ttk.Label(r, text="  Stato: -")
        self.tr_status.pack(side="left", padx=12)

    def save_trunk(self):
        v = {k: x.get().strip() for k, x in self.tr_vars.items()}
        if not v["port"].isdigit() or not v["expires"].isdigit() or not v["prefix"].isdigit():
            return messagebox.showerror("Valore non valido", "Porta, rinnovo e prefisso devono essere numeri.")
        if v["prefix"] == str(CFG.get("voicemail_ext", "90")) or v["prefix"] in CFG.get("info_exts", {}).values():
            return messagebox.showerror("Prefisso in conflitto", "Il prefisso coincide con un numero di servizio.")
        with CFG_LOCK:
            CFG["trunk"] = {**DEFAULTS["trunk"], **v, "port": int(v["port"]), "expires": int(v["expires"]), "enabled": self.tr_on.get()}
            save_cfg()
        log.info("Impostazioni della linea esterna salvate")

    def refresh_trunk(self):
        if not hasattr(self, "tr_status"):
            return
        if self.sip and getattr(self.sip, "trunk", None):
            ok, txt = self.sip.trunk.registered, self.sip.trunk.status
        else:
            st = read_trunk_status()
            ok, txt = (st[0], st[1]) if st else (False, "server non avviato")
        self.tr_status.config(text="  Stato: " + ("REGISTRATA - " if ok else "non registrata - ") + txt,
                              foreground="#1b7f2a" if ok else "#b00020")

    def save_messages(self):
        ext = self.vm_ext.get().strip()
        if not ext.isdigit():
            return messagebox.showerror("Valore non valido", "Il numero del tasto Messages deve essere un numero.")
        try:
            to, mx = int(self.vm_to.get()), int(self.vm_mx.get())
        except ValueError:
            return messagebox.showerror("Valore non valido", "Secondi: inserisci numeri interi.")
        with CFG_LOCK:
            CFG.update(voicemail_enabled=self.vm_on.get(), voicemail_ext=ext, voicemail_timeout=max(5, to),
                       voicemail_max=max(10, mx), voicemail_greeting=self.vm_gr.get().strip())
            save_cfg()
        log.info("Impostazioni della segreteria salvate (riavvia i telefoni se hai cambiato il numero)")

    def refresh_messages(self):
        sel = self.mtree.selection()
        self.mtree.delete(*self.mtree.get_children())
        if not VM_DIR.is_dir():
            return
        for d in sorted(VM_DIR.iterdir()):
            if not d.is_dir():
                continue
            for heard in (False, True):
                for f in vm_files(d.name, heard):
                    t, frm = vm_info(f)
                    try:
                        with wave.open(str(f), "rb") as w:
                            dur = "%d s" % round(w.getnframes() / float(w.getframerate()))
                    except (OSError, wave.Error):
                        dur = "?"
                    self.mtree.insert("", "end", iid=str(f), values=(
                        d.name, time.strftime("%d/%m/%Y %H:%M", t) if t else "", frm, dur, "ascoltato" if heard else "NUOVO"))
        for i in sel:
            if self.mtree.exists(i):
                self.mtree.selection_add(i)

    def play_message(self):
        sel = self.mtree.selection()
        if not sel:
            return
        try:
            if os.name == "nt":
                os.startfile(sel[0])  # noqa
            else:
                subprocess.Popen(["xdg-open", sel[0]])
        except Exception as e:  # noqa
            messagebox.showinfo("Messaggio", sel[0] + f"\n{e}")

    def del_message(self):
        sel = self.mtree.selection()
        if sel and messagebox.askyesno("Elimina", "Eliminare il messaggio selezionato?"):
            ext = Path(sel[0]).parent.name if Path(sel[0]).parent.name != "ascoltati" else Path(sel[0]).parent.parent.name
            Path(sel[0]).unlink(missing_ok=True)
            self.refresh_messages()
            if self.sip:
                self.sip.mwi_notify(ext)

    def open_vmdir(self):
        VM_DIR.mkdir(exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(VM_DIR)  # noqa
            else:
                subprocess.Popen(["xdg-open", str(VM_DIR)])
        except Exception as e:  # noqa
            messagebox.showinfo("Cartella", str(VM_DIR) + f"\n{e}")

    # ---------------------------------------------------------------- tab chiama
    def tab_call(self, tab):
        ttk.Label(tab, wraplength=860, text=(
            "Scegli uno o piu' interni (tieni premuto Ctrl o Maiusc per selezionarne piu' di uno): il server li chiama, "
            "il telefono squilla e quando rispondi senti il messaggio che hai scritto, con la musica di sottofondo se "
            "e' attiva. Solo gli interni registrati (con il pallino) possono rispondere.")).pack(anchor="w", pady=(0, 8))
        self.ctree = ttk.Treeview(tab, columns=("ext", "name", "st"), show="headings", height=9, selectmode="extended")
        for c, t, w in (("ext", "Interno", 90), ("name", "Nome", 260), ("st", "Stato", 260)):
            self.ctree.heading(c, text=t)
            self.ctree.column(c, width=w, anchor="w")
        self.ctree.pack(fill="both", expand=True)
        r = ttk.Frame(tab)
        r.pack(fill="x", pady=(10, 0))
        ttk.Label(r, text="Messaggio:").pack(side="left")
        self.call_text = tk.StringVar(value="")
        ttk.Entry(r, textvariable=self.call_text, width=70).pack(side="left", padx=6, fill="x", expand=True)
        r = ttk.Frame(tab)
        r.pack(fill="x", pady=8)
        ttk.Button(r, text="Chiama i selezionati", command=lambda: self.do_call(False)).pack(side="left", padx=(0, 6))
        ttk.Button(r, text="Chiama tutti gli interni registrati", command=lambda: self.do_call(True)).pack(side="left", padx=6)
        ttk.Label(r, foreground="#555", text="  (senza messaggio dice: \"Chiamata dal centralino\")").pack(side="left")

    def refresh_calllist(self):
        reg = self.sip.reg if self.sip else (self.managed or {})
        with CFG_LOCK:
            names = {p["ext"]: p["name"] for p in CFG["phones"].values()}
        for e in reg:
            names.setdefault(e, "")
        sel = set(self.ctree.selection())
        self.ctree.delete(*self.ctree.get_children())
        for e in sorted(names):
            r = reg.get(e)
            st = f"● registrato ({r['addr'][0]})" if r and r["exp"] > time.time() else "○ non registrato"
            self.ctree.insert("", "end", iid=e, values=(e, names[e], st))
        for e in sel:
            if self.ctree.exists(e):
                self.ctree.selection_add(e)

    def do_call(self, everyone):
        reg = self.sip.reg if self.sip else (self.managed or {})
        if everyone:
            exts = [e for e, r in reg.items() if r["exp"] > time.time()]
        else:
            exts = list(self.ctree.selection())
        if not exts:
            return messagebox.showinfo("Nessun interno", "Seleziona almeno un interno" + (" registrato." if everyone else "."))
        r = request_call(self.sip, exts, self.call_text.get())
        if r is None:
            return messagebox.showwarning("Server fermo", "Avvia prima il server.")
        log.info("CHIAMATA: richiesta agli interni %s", ", ".join(exts))

    # ---------------------------------------------------------------- tab sveglie
    def tab_alarms(self, tab):
        ttk.Label(tab, wraplength=860, text=(
            "Alle ore indicate il server chiama l'interno scelto: il telefono squilla e, quando rispondi, una voce dice "
            "l'ora e il messaggio che hai scritto. Se non rispondi il server riprova dopo qualche minuto. "
            "Il telefono deve essere acceso e registrato, e il programma in funzione a quell'ora.")).pack(anchor="w", pady=(0, 8))
        self.atree = ttk.Treeview(tab, columns=("ext", "time", "days", "text", "on"), show="headings", height=8,
                                  selectmode="browse")
        for c, t, w in (("ext", "Interno", 80), ("time", "Ora", 70), ("days", "Giorni", 150),
                        ("text", "Messaggio in piu'", 380), ("on", "Stato", 80)):
            self.atree.heading(c, text=t)
            self.atree.column(c, width=w, anchor="w")
        self.atree.pack(fill="both", expand=True)
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=8)
        ttk.Button(bar, text="Aggiungi sveglia", command=self.add_alarm).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Attiva / spegni", command=self.toggle_alarm).pack(side="left", padx=6)
        ttk.Button(bar, text="Rimuovi", command=self.del_alarm).pack(side="left", padx=6)
        ttk.Button(bar, text="Prova ora", command=self.test_alarm).pack(side="left", padx=(18, 6))

    def refresh_alarms(self):
        self.atree.delete(*self.atree.get_children())
        for i, x in enumerate(CFG.get("alarms", [])):
            self.atree.insert("", "end", iid=str(i), values=(
                x.get("ext", ""), x.get("time", ""), days_label(x.get("days", range(7))), x.get("text", ""),
                "attiva" if x.get("enabled", True) else "spenta"))

    def add_alarm(self):
        ext = simpledialog.askstring("Sveglia", "Interno da chiamare (es. 101):", parent=self)
        if not ext or not ext.strip().isdigit():
            return
        hhmm = simpledialog.askstring("Sveglia", "Ora (es. 06:30):", parent=self)
        if not hhmm or not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", hhmm.strip()):
            return messagebox.showerror("Ora non valida", "Scrivi l'ora cosi': 06:30")
        days = simpledialog.askstring("Sveglia", "Giorni (tutti, lun-ven, sab-dom, lun,mer,ven):",
                                      initialvalue="tutti", parent=self)
        try:
            dl = parse_days(days)
        except ValueError as e:
            return messagebox.showerror("Giorni non validi", str(e))
        text = simpledialog.askstring("Sveglia", "Frase da leggere dopo l'ora (facoltativa):", parent=self) or ""
        h, m = hhmm.strip().split(":")
        with CFG_LOCK:
            CFG.setdefault("alarms", []).append({"ext": ext.strip(), "time": f"{int(h):02d}:{m}", "days": dl,
                                                 "text": text.strip(), "enabled": True})
            save_cfg()
        self.refresh_alarms()

    def _sel_alarm(self):
        sel = self.atree.selection()
        if not sel:
            messagebox.showinfo("Seleziona una sveglia", "Scegli prima una sveglia dalla lista.")
            return None
        return int(sel[0])

    def toggle_alarm(self):
        i = self._sel_alarm()
        if i is None:
            return
        with CFG_LOCK:
            a = CFG["alarms"][i]
            a["enabled"] = not a.get("enabled", True)
            save_cfg()
        self.refresh_alarms()

    def del_alarm(self):
        i = self._sel_alarm()
        if i is None:
            return
        with CFG_LOCK:
            CFG["alarms"].pop(i)
            save_cfg()
        self.refresh_alarms()

    def test_alarm(self):
        i = self._sel_alarm()
        if i is None:
            return
        r = request_alarm_test(self.sip, CFG["alarms"][i]["ext"])
        if r is None:
            return messagebox.showwarning("Server fermo", "Avvia prima il server.")
        messagebox.showinfo("Sveglia", "Chiamata avviata: il telefono dovrebbe squillare a momenti."
                            if r else "C'e' gia' una sveglia in corso per quell'interno.")

    # ---------------------------------------------------------------- tab altra casa
    def tab_peers(self, tab):
        ttk.Label(tab, wraplength=860, text=(
            "Per far chiamare tra loro i telefoni di due case: in ogni casa gira questo programma su un dispositivo "
            "sempre acceso con Tailscale. Qui indichi il server dell'altra casa. Ogni casa deve avere interni diversi "
            "(per esempio 101, 102... qui e 201, 202... li'): per l'altra casa imposta il 'Primo interno' prima di "
            "collegare i suoi telefoni. Le chiamate verso gli interni che iniziano con il prefisso indicato vengono "
            "inoltrate all'altro server, audio compreso.")).pack(anchor="w", pady=(0, 8))
        self.peertree = ttk.Treeview(tab, columns=("prefix", "host", "port"), show="headings", height=5, selectmode="browse")
        for c, t, w in (("prefix", "Prefisso interni", 140), ("host", "IP Tailscale del server", 220), ("port", "Porta", 80)):
            self.peertree.heading(c, text=t)
            self.peertree.column(c, width=w, anchor="w")
        self.peertree.pack(fill="x")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=8)
        ttk.Button(bar, text="Aggiungi collegamento", command=self.add_peer).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Rimuovi", command=self.del_peer).pack(side="left", padx=6)
        f = ttk.Frame(tab)
        f.pack(fill="x", pady=(14, 0))
        ttk.Label(f, text="Primo interno assegnato ai telefoni nuovi di questa casa:").pack(side="left")
        self.firstext_var = tk.StringVar(value=str(CFG["first_extension"]))
        ttk.Entry(f, textvariable=self.firstext_var, width=8).pack(side="left", padx=6)
        ttk.Button(f, text="Salva", command=self.save_firstext).pack(side="left")

    def add_peer(self):
        pre = simpledialog.askstring("Altra casa", "Prefisso degli interni dell'altra casa\n(per esempio 2 per 201, 202...):", parent=self)
        if not pre or not pre.strip().isdigit():
            return
        host = simpledialog.askstring("Altra casa", "IP Tailscale del server dell'altra casa\n(100.x.y.z):", parent=self)
        if not host or not IP_RE.match(host.strip()):
            return messagebox.showerror("IP non valido", "Scrivi l'IP Tailscale, per esempio 100.80.1.2.")
        with CFG_LOCK:
            CFG["peers"] = [x for x in CFG["peers"] if str(x.get("prefix")) != pre.strip()] + \
                           [{"prefix": pre.strip(), "host": host.strip(), "port": 5060}]
            save_cfg()
        self.refresh_peers()

    def del_peer(self):
        sel = self.peertree.selection()
        if not sel:
            return
        with CFG_LOCK:
            CFG["peers"] = [x for x in CFG["peers"] if str(x.get("prefix")) != sel[0]]
            save_cfg()
        self.refresh_peers()

    def save_firstext(self):
        v = self.firstext_var.get().strip()
        if not v.isdigit():
            return messagebox.showerror("Valore non valido", "Il primo interno deve essere un numero.")
        with CFG_LOCK:
            CFG["first_extension"] = int(v)
            save_cfg()
        messagebox.showinfo("Salvato", "Vale per i telefoni nuovi che si collegheranno da ora.")

    def refresh_peers(self):
        self.peertree.delete(*self.peertree.get_children())
        for x in CFG.get("peers", []):
            self.peertree.insert("", "end", iid=str(x["prefix"]), values=(x["prefix"], x["host"], x.get("port", 5060)))

    # ---------------------------------------------------------------- tab collegamento
    def tab_help(self, tab):
        self.help = tk.Text(tab, wrap="word", font=("TkDefaultFont", 10), borderwidth=0)
        sb = ttk.Scrollbar(tab, command=self.help.yview)
        self.help.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.help.pack(fill="both", expand=True)

    def refresh_help(self):
        if not hasattr(self, "help"):
            return
        self.help.config(state="normal")
        self.help.delete("1.0", "end")
        self.help.insert("1.0", HELP_TEXT.format(ip=self.ip_var.get().strip() or "?"))
        self.help.config(state="disabled")

    # ---------------------------------------------------------------- tab log
    def tab_log(self, tab):
        self.logw = tk.Text(tab, wrap="none", height=20, font=("Courier", 9), state="disabled")
        sb = ttk.Scrollbar(tab, command=self.logw.yview)
        self.logw.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logw.pack(fill="both", expand=True)
        self.logw.tag_config("warn", foreground="#c25500")
        self.logw.tag_config("ok", foreground="#1b7f2a")
        self.logw.tag_config("new", foreground="#0b5cad", font=("Courier", 9, "bold"))
        ttk.Button(tab, text="Pulisci", command=self.clear_log).pack(anchor="e", pady=(6, 0))

    def clear_log(self):
        self.logw.config(state="normal")
        self.logw.delete("1.0", "end")
        self.logw.config(state="disabled")

    def poll_log(self):
        items = []
        while True:
            try:
                items.append(self.logq.get_nowait())
            except queue.Empty:
                break
        if items:
            self.logw.config(state="normal")
            for lvl, msg in items:
                tag = "warn" if lvl >= logging.WARNING else "ok" if "REGISTRATO" in msg else \
                      "new" if "NUOVO TELEFONO" in msg else ""
                self.logw.insert("end", msg + "\n", tag)
            if int(self.logw.index("end-1c").split(".")[0]) > 2000:
                self.logw.delete("1.0", "500.0")
            self.logw.see("end")
            self.logw.config(state="disabled")
        self.after(200, self.poll_log)

    # ---------------------------------------------------------------- server
    def tick(self):
        self._n = getattr(self, "_n", 0) + 1
        if self._n % 3 == 0:
            self.refresh_calllist()
        if self._n % 6 == 0:
            self.refresh_messages()
        if self._n % 2 == 0:
            self.refresh_trunk()
        if self.sip:
            check_alarms(self.sip)
        self.sp_manage()
        if not self.servers:
            st = read_status()
            if st is not None:
                if self.managed is None:
                    self.enter_managed()
                self.managed = st
                reload_cfg_if_changed()
                self.tail_logfile()
            elif self.managed is not None:
                self.managed = None
                self.btn.config(text="Avvia server")
                self.status.config(text=" FERMO ", bg="#b00020")
                log.info("Il server in background si e' fermato.")
        self.refresh_phones()
        self.after(1000, self.tick)

    def enter_managed(self):
        self.btn.config(text="Ferma server in background")
        self.status.config(text=" ATTIVO IN BACKGROUND ", bg="#1b7f2a")
        try:
            self.log_pos = max(0, LOG_PATH.stat().st_size - 4000)
        except OSError:
            self.log_pos = 0

    def tail_logfile(self):
        try:
            with open(LOG_PATH, "rb") as f:
                f.seek(0, 2)
                if f.tell() < self.log_pos:
                    self.log_pos = 0
                f.seek(self.log_pos)
                data = f.read()
                self.log_pos = f.tell()
        except OSError:
            return
        for line in data.decode("utf-8", "replace").splitlines():
            self.logq.put((logging.INFO, line))

    def toggle(self):
        if self.managed is not None:
            ok, msg = stop_background()
            self.managed = None
            self.btn.config(text="Avvia server")
            self.status.config(text=" FERMO ", bg="#b00020")
            return messagebox.showinfo("Background", msg) if ok else messagebox.showwarning("Background", msg)
        self.stop() if self.servers else self.start()

    def start(self):
        global SERVER_IP
        if self.servers:
            return
        st = read_status()
        if st is not None:
            self.managed = st
            self.enter_managed()
            return
        ip = self.ip_var.get().strip()
        if not IP_RE.match(ip):
            return messagebox.showerror("IP non valido", "Scrivi l'IP del PC, per esempio 192.168.1.10.")
        SERVER_IP = ip
        try:
            self.tftp = TftpServer(69)
        except PermissionError:
            return messagebox.showerror(
                "Permesso negato",
                "Per aprire la porta 69 il programma deve essere avviato come amministratore.\n\n"
                "Windows: apri il prompt dei comandi come amministratore.\n"
                "Linux/Mac: avvialo con sudo.")
        except OSError as e:
            return messagebox.showerror("Porta 69 occupata", f"C'e' gia' un server TFTP attivo?\n\n{e}")
        try:
            self.sip = SipServer(5060)
        except OSError as e:
            self.tftp.sock.close()
            self.tftp = None
            return messagebox.showerror("Porta 5060 occupata", f"C'e' gia' un server SIP attivo?\n\n{e}")
        self.servers = [self.tftp, self.sip]
        globals()["NTP_OVERRIDE"] = None
        if CFG["enable_sntp"]:
            try:
                self.servers.append(SntpServer(123))
            except OSError as e:
                sntp_failed(e)
        try:
            self.servers.append(IdleHttpServer(int(CFG.get("http_port", 8080))))
        except OSError as e:
            log.warning("Server web (porta %s) non avviato: %s. Immagine inattiva e rubrica non disponibili.",
                        CFG.get("http_port", 8080), e)
        try:
            self.servers.append(InfoPrewarm())
            self.servers.append(SccpProbe(2000))
        except OSError as e:
            log.info("Diagnostica SCCP (porta 2000) non avviata: %s", e)
        build_ringtones()
        for s in self.servers:
            s.start()
        self.btn.config(text="Ferma server")
        self.status.config(text=f" ATTIVO su {ip} ", bg="#1b7f2a")
        log.info("Server attivi su %s. Accendi o riavvia i telefoni. [versione %s, cartella %s]", ip, PROG_VERSION, BASE)
        self.refresh_rings()
        self.refresh_fw()

    def stop(self):
        for s in self.servers:
            s.stop()
        self.servers = []
        self.tftp = self.sip = None
        self.btn.config(text="Avvia server")
        self.status.config(text=" FERMO ", bg="#b00020")
        log.info("Server fermati.")

    def on_close(self):
        sp = self.softphone
        if sp:
            try:
                sp.stop()
            except Exception:  # noqa
                pass
        self.stop()
        self.destroy()


CRASH_LOG = BASE / "crash.log"


def crash_note(text):
    try:
        with open(CRASH_LOG, "a", encoding="utf-8") as f:
            f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
    except Exception:  # noqa
        pass


def install_crash_log():
    """Se il programma si chiude da solo scrive il motivo in crash.log (accanto al programma)."""
    import faulthandler
    import traceback
    import atexit
    try:
        fh = open(CRASH_LOG, "a", buffering=1)
        faulthandler.enable(file=fh, all_threads=True)       # arresti improvvisi (anche di Tk / librerie native)
        globals()["_FAULT_FILE"] = fh
    except Exception:  # noqa
        pass
    crash_note(f"avvio versione {PROG_VERSION} (pid {os.getpid()})")
    atexit.register(lambda: crash_note("uscita normale del programma"))
    old = sys.excepthook

    def hook(et, ev, tb):
        crash_note("ERRORE NON GESTITO:\n" + "".join(traceback.format_exception(et, ev, tb)))
        old(et, ev, tb)

    sys.excepthook = hook

    def thook(a):
        crash_note(f"ERRORE NEL THREAD {a.thread.name if a.thread else '?'}:\n"
                   + "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))

    threading.excepthook = thook


def gui():
    global CFG
    if tk is None:
        sys.exit("Tkinter non e' installato. Su Linux:  sudo apt install python3-tk")
    CFG = load_cfg()
    TFTP_DIR.mkdir(exist_ok=True)
    CUSTOM_RING.mkdir(parents=True, exist_ok=True)
    install_crash_log()
    import traceback
    try:
        app = App()

        def cb_exc(et, ev, tb):                       # errori dentro i pulsanti/timer: non chiudono la finestra, ma li registro
            crash_note("ERRORE NELLA FINESTRA:\n" + "".join(traceback.format_exception(et, ev, tb)))
            log.error("Errore nella finestra: %s: %s (dettagli in crash.log)", et.__name__, ev)

        app.report_callback_exception = cb_exc
        app.mainloop()
    except BaseException as e:  # noqa
        crash_note("CHIUSURA PER ERRORE:\n" + traceback.format_exc())
        try:
            messagebox.showerror("Il programma si chiude", f"{type(e).__name__}: {e}\n\nDettagli in:\n{CRASH_LOG}")
        except Exception:  # noqa
            pass
        raise


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main()
    else:
        gui()
