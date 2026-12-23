#!/usr/bin/env python3
"""Genera cartelera.ics a partir de las fichas de index.html, sin dependencias.

Cada ficha tiene data-calendar-id (estable), date (última fecha seleccionada,
YYYY-MM-DD), category, status y location. Reservada exige start/end ISO 8601
con zona explícita; sale es opcional, fecha local o ISO con desplazamiento.
Para actualizar una ficha existente, conservar su ID y volver a generar el ICS.
Ejecutar: python3 generar_calendario.py
"""
from datetime import date, datetime, time, timedelta, timezone
from html import unescape
from pathlib import Path
import argparse
import re
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
NY = ZoneInfo("America/New_York")
CATS = {"Ópera", "Teatro", "Danza", "Música", "Artes visuales", "Literatura"}
STATES = {"Reservada", "Prioritaria", "En consideración"}

def plain(h):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", h)).split())
def field(h, k):
    m = re.search(r'<div class="fmr-entrada-'+k+r'">([\s\S]*?)</div>', h)
    return plain(m[1]) if m else ""
def ics(s):
    return str(s).replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,")
def utc(d):
    return d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
def iso(s):
    d = datetime.fromisoformat(s)
    if d.utcoffset() is None: raise ValueError("Fecha sin zona: "+s)
    return d
def alarm(trigger, msg):
    return ["BEGIN:VALARM", "ACTION:DISPLAY", trigger, "DESCRIPTION:"+ics(msg), "END:VALARM"]
def fold(s):
    out, row, limit = [], "", 75
    for ch in s:
        if len((row+ch).encode("utf-8")) > limit:
            out.append(row); row=" "; limit=75
        row += ch
    out.append(row)
    return "\r\n".join(out)
def previous_events(path):
    if not path.exists(): return {}
    raw = re.sub(r"\r?\n[ \t]", "", path.read_text(encoding="utf-8"))
    return {re.search(r"^UID:(.*)$", ev, re.M)[1]: ev.splitlines()[1:-1] for ev in re.findall(r"^BEGIN:VEVENT\n[\s\S]*?^END:VEVENT",raw,re.M) if re.search(r"^UID:",ev,re.M)}
def event_version(lines, old, stamp):
    versionless=lambda ls:[l for l in ls if not l.startswith(("DTSTAMP:","SEQUENCE:"))]
    seq=next((int(l.split(":")[1]) for l in old if l.startswith("SEQUENCE:")),0)
    if old and versionless(old)==versionless(lines):
        return old
    if old: seq+=1
    return lines[:1]+["DTSTAMP:"+stamp,"SEQUENCE:"+str(seq)]+lines[1:]
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--stamp",default=utc(datetime.now(timezone.utc)))
    args=parser.parse_args()
    source=(ROOT/"index.html").read_text(encoding="utf-8")
    target=ROOT/"cartelera.ics"
    previous=previous_events(target)
    cards=re.findall(r'<article class="mag-lead"([^>]*)>([\s\S]*?)</article>|<details class="mag-card"([^>]*)>([\s\S]*?)</details>',source)
    if not cards: raise ValueError("Sin fichas")
    all_events=[]; ids=set(); sale_groups={}
    for a,h,b,j in cards:
        params={k:unescape(v) for k,v in re.findall(r'data-calendar-([\w-]+)="([^"]*)"', a or b)}
        h=h or j
        uid=params["id"]+"@vitabrevis.art"
        if uid in ids: raise ValueError("ID duplicado: "+uid)
        ids.add(uid)
        title=field(h,"title"); category=params["category"]; status=params["status"]
        if not title or category not in CATS or status not in STATES: raise ValueError("Ficha inválida: "+uid)
        day=date.fromisoformat(params["date"])
        location=params["location"]
        dat=re.search(r'<div class="fmr-entrada-datos">([\s\S]*?)</div>',h)
        spans=[plain(x) for x in re.findall(r"<span[^>]*>([\s\S]*?)</span>",dat[1])] if dat else []
        links=[(unescape(u),plain(t)) for u,t in re.findall(r'<a href="(https?://[^"]+)"[^>]*>([\s\S]*?)</a>',dat[1])] if dat else []
        if not links or not spans: raise ValueError("Faltan datos: "+uid)
        desc=[category+" · "+status,field(h,"autor"),field(h,"kicker"),field(h,"texto"),*spans]
        if status=="Reservada":
            start=iso(params["start"]); end=iso(params["end"])
            if end<=start or start.date()!=day: raise ValueError("Horarios inválidos")
            lines=["UID:"+uid,"DTSTART:"+utc(start),"DTEND:"+utc(end),"SUMMARY:"+ics(title+" · "+location.split(" · ")[0]+" [Reservada]"),"STATUS:CONFIRMED","TRANSP:OPAQUE"]
            alarms=alarm("TRIGGER:-P7D","En una semana: "+title)+alarm("TRIGGER:-PT24H","Mañana: "+title)
        else:
            lines=["UID:"+uid,"DTSTART;VALUE=DATE:"+day.strftime("%Y%m%d"),"DTEND;VALUE=DATE:"+(day+timedelta(days=1)).strftime("%Y%m%d"),"SUMMARY:"+ics("Última fecha · "+title+" · "+location.split(" · ")[0]+(" ★" if status=="Prioritaria" else "")),"STATUS:TENTATIVE","TRANSP:TRANSPARENT"]
            desc.insert(1,"Fecha de referencia: última función incluida en la selección de Vita Brevis, no necesariamente el cierre de toda la producción. No es una reserva.")
            remind=datetime.combine(day-timedelta(days=14),time(9),NY)
            alarms=alarm("TRIGGER;VALUE=DATE-TIME:"+utc(remind),"Quedan dos semanas para la última fecha seleccionada de "+title)
            if status=="Prioritaria" and params.get("sale"):
                sale=params["sale"]
                if "T" in sale: reminder=iso(sale)-timedelta(days=1); msg="Mañana abre la venta: "+title
                else:
                    reminder=datetime.combine(date.fromisoformat(sale)-timedelta(days=1),time(9),NY);msg="Mañana abre la venta: "+title+" (hora por confirmar)"
                group=sale_groups.setdefault((utc(reminder),location),[])
                group.append((uid,title,msg))
        lines+=["LOCATION:"+ics(location),"CATEGORIES:"+ics(category)+","+ics(status),"DESCRIPTION:"+ics("\n".join(filter(None,desc+[label+": "+url for url,label in links]+["Cartelera: https://vitabrevis.art/#proximas"]))),"URL:"+links[0][0]]+alarms
        all_events.append((day,uid,lines))
    header=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Vita Brevis//Cartelera cultural//ES","CALSCALE:GREGORIAN","METHOD:PUBLISH","X-WR-CALNAME:Vita Brevis — Cartelera cultural","X-WR-CALDESC:Selección cultural. Una cita por producción; las últimas fechas no son reservas.","X-PUBLISHED-TTL:PT6H","REFRESH-INTERVAL;VALUE=DURATION:PT6H"]
    # Un aviso por fecha y teatro, aunque abran varias ventas a la vez.
    for (trigger,location), group in sale_groups.items():
        first=group[0][0]
        message=group[0][2] if len(group)==1 else "Mañana abre la venta: "+location+" · "+", ".join(x[1] for x in group)
        next(lines for _,uid,lines in all_events if uid==first).extend(alarm("TRIGGER;VALUE=DATE-TIME:"+trigger,message))
    for _,uid,lines in sorted(all_events):
        header+=["BEGIN:VEVENT"]+event_version(lines,previous.get(uid,[]),args.stamp)+["END:VEVENT"]
    header+=["END:VCALENDAR"]
    target.write_bytes(("\r\n".join(fold(l) for l in header)+"\r\n").encode("utf-8"))
    print(f"{len(all_events)} citas, {len(ids)} UIDs únicos")
if __name__=="__main__":main()
