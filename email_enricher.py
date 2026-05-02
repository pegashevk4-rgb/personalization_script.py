"""
Email Enricher для B2B базы российских IT-компаний
────────────────────────────────────────────────────
Читает CSV → транслитерирует имена → генерирует email-варианты
→ (опционально) проверяет через Hunter.io API или SMTP
→ записывает результат обратно в CSV

Запуск:
    pip install requests
    python email_enricher.py --input russian_it_companies.csv
    python email_enricher.py --input russian_it_companies.csv --hunter-key YOUR_KEY
    python email_enricher.py --input russian_it_companies.csv --smtp
"""

import csv
import re
import time
import smtplib
import argparse
import socket
from pathlib import Path
from typing import Optional

try:
    import requests
    REQUESTS_OK = True
except ImportError:
    REQUESTS_OK = False
    print("⚠️  requests не установлен. Hunter.io проверка недоступна. pip install requests")


# ═════════════════════════════════════════════════════════════════════════════
# 1. ТРАНСЛИТЕРАЦИЯ  (ГОСТ 7.79-2000 система Б, адаптирована под email)
# ═════════════════════════════════════════════════════════════════════════════

TRANSLIT_MAP = {
    'а': 'a',  'б': 'b',  'в': 'v',  'г': 'g',  'д': 'd',
    'е': 'e',  'ё': 'yo', 'ж': 'zh', 'з': 'z',  'и': 'i',
    'й': 'y',  'к': 'k',  'л': 'l',  'м': 'm',  'н': 'n',
    'о': 'o',  'п': 'p',  'р': 'r',  'с': 's',  'т': 't',
    'у': 'u',  'ф': 'f',  'х': 'kh', 'ц': 'ts', 'ч': 'ch',
    'ш': 'sh', 'щ': 'sch','ъ': '',   'ы': 'y',  'ь': '',
    'э': 'e',  'ю': 'yu', 'я': 'ya',
}


def transliterate(text: str) -> str:
    """Транслитерирует кириллицу → латиницу."""
    result = []
    for ch in text.lower():
        result.append(TRANSLIT_MAP.get(ch, ch))
    # Оставляем только буквы, цифры и дефис
    clean = re.sub(r'[^a-z0-9\-]', '', ''.join(result))
    return clean


def parse_name(full_name: str) -> tuple[str, str]:
    """
    Разбивает «Имя Фамилия» или «Имя Отчество Фамилия» на (first, last).
    Для трёх слов: первое = имя, последнее = фамилия (отчество игнорируем).
    """
    parts = full_name.strip().split()
    if len(parts) == 0:
        return '', ''
    if len(parts) == 1:
        return transliterate(parts[0]), ''
    first = transliterate(parts[0])
    last  = transliterate(parts[-1])
    return first, last


# ═════════════════════════════════════════════════════════════════════════════
# 2. ГЕНЕРАЦИЯ EMAIL-ВАРИАНТОВ
# ═════════════════════════════════════════════════════════════════════════════

def extract_domain(site: str) -> str:
    """Извлекает чистый домен из URL или строки типа 'yandex.ru'."""
    site = site.strip().lower()
    site = re.sub(r'^https?://', '', site)
    site = re.sub(r'^www\.', '', site)
    site = site.split('/')[0]   # убираем путь
    return site


def generate_email_variants(first: str, last: str, domain: str) -> list[str]:
    """Возвращает список вероятных email-адресов (от наиболее к наименее вероятному)."""
    if not domain or not first:
        return []

    f  = first
    l  = last
    fi = f[0] if f else ''
    li = l[0] if l else ''

    variants = []
    if l:
        variants += [
            f"{f}.{l}@{domain}",       # ivan.petrov@     ← самый частый
            f"{f}{l}@{domain}",         # ivanpetrov@
            f"{fi}.{l}@{domain}",       # i.petrov@
            f"{fi}{l}@{domain}",        # ipetrov@
            f"{l}.{f}@{domain}",        # petrov.ivan@
            f"{l}{fi}@{domain}",        # petrovi@
            f"{f}@{domain}",            # ivan@
            f"{l}@{domain}",            # petrov@
        ]
    else:
        variants += [f"{f}@{domain}"]

    return variants


# ═════════════════════════════════════════════════════════════════════════════
# 3. HUNTER.IO ПРОВЕРКА
# ═════════════════════════════════════════════════════════════════════════════

def hunter_verify(email: str, api_key: str) -> dict:
    """
    Проверяет email через Hunter.io Email Verifier API.
    Возвращает {'status': 'valid'|'invalid'|'unknown', 'score': int, 'regexp': bool}
    Бесплатный план: 50 запросов/мес.
    """
    if not REQUESTS_OK:
        return {'status': 'skipped', 'score': 0}
    try:
        url = "https://api.hunter.io/v2/email-verifier"
        resp = requests.get(url, params={"email": email, "api_key": api_key}, timeout=10)
        data = resp.json().get("data", {})
        return {
            'status': data.get('status', 'unknown'),
            'score':  data.get('score', 0),
            'regexp': data.get('regexp', False),
        }
    except Exception as e:
        return {'status': 'error', 'score': 0, 'error': str(e)}


def hunter_find(first: str, last: str, domain: str, api_key: str) -> Optional[str]:
    """
    Ищет email через Hunter.io Email Finder API по имени и домену.
    """
    if not REQUESTS_OK or not last:
        return None
    try:
        url = "https://api.hunter.io/v2/email-finder"
        resp = requests.get(url, params={
            "domain":     domain,
            "first_name": first,
            "last_name":  last,
            "api_key":    api_key,
        }, timeout=10)
        data = resp.json().get("data", {})
        return data.get("email")
    except Exception:
        return None


# ═════════════════════════════════════════════════════════════════════════════
# 4. SMTP ВАЛИДАЦИЯ (без отправки письма)
# ═════════════════════════════════════════════════════════════════════════════

def smtp_verify(email: str, timeout: int = 10) -> str:
    """
    Проверяет email через SMTP RCPT TO без отправки письма.
    Возвращает 'valid' | 'invalid' | 'unknown'

    ⚠️  Многие почтовые серверы блокируют такую проверку (грейлистинг, catch-all).
        Используйте как вспомогательный инструмент, не как истину в последней инстанции.
    """
    domain = email.split('@')[-1]
    try:
        # 1. Получаем MX-запись
        import dns.resolver
        mx_records = dns.resolver.resolve(domain, 'MX')
        mx_host = str(sorted(mx_records, key=lambda r: r.preference)[0].exchange)
    except Exception:
        # Fallback: пробуем напрямую на домен
        mx_host = domain

    try:
        with smtplib.SMTP(mx_host, 25, timeout=timeout) as smtp:
            smtp.ehlo('check.local')
            smtp.mail('noreply@check.local')
            code, _ = smtp.rcpt(email)
            return 'valid' if code == 250 else 'invalid'
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPServerDisconnected):
        return 'invalid'
    except Exception:
        return 'unknown'


# ═════════════════════════════════════════════════════════════════════════════
# 5. ОСНОВНОЙ ПАЙПЛАЙН
# ═════════════════════════════════════════════════════════════════════════════

# Возможные названия столбцов в CSV (регистронезависимо)
COL_ALIASES = {
    'company': ['название компании', 'company', 'компания', 'name'],
    'site':    ['сайт', 'site', 'website', 'url', 'домен'],
    'lpr':     ['имя лпр', 'имя', 'лпр', 'ceo', 'founder', 'name', 'lpr_name', 'lpr name'],
    'title':   ['должность лпр', 'должность', 'title', 'position', 'lpr_title'],
    'email':   ['email лпр', 'email', 'e-mail', 'почта'],
}


def find_col(headers: list[str], key: str) -> Optional[str]:
    """Ищет столбец по списку алиасов."""
    for h in headers:
        if h.strip().lower() in COL_ALIASES[key]:
            return h
    return None


def process_csv(
    input_path: str,
    output_path: Optional[str] = None,
    hunter_key: Optional[str] = None,
    use_smtp: bool = False,
    delay: float = 1.2,
) -> None:

    input_path  = Path(input_path)
    output_path = Path(output_path) if output_path else input_path.with_name(
        input_path.stem + "_enriched.csv"
    )

    # ── Чтение ──────────────────────────────────────────────────────────────
    with open(input_path, encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        rows    = list(reader)

    print(f"📂  Прочитано {len(rows)} строк из {input_path.name}")
    print(f"    Столбцы: {headers}\n")

    # Определяем нужные столбцы
    col = {k: find_col(headers, k) for k in COL_ALIASES}

    if not col['site'] or not col['lpr']:
        raise ValueError(
            f"Не найдены обязательные столбцы 'Сайт' / 'Имя ЛПР'.\n"
            f"Найденные столбцы: {headers}"
        )

    # ── Новые столбцы ────────────────────────────────────────────────────────
    new_cols = [
        'Email ЛПР (сгенерирован)',
        'Email источник',
        'Все варианты email',
        'Статус проверки',
    ]

    # ── Обработка строк ──────────────────────────────────────────────────────
    for i, row in enumerate(rows, 1):
        site      = row.get(col['site'], '').strip()
        full_name = row.get(col['lpr'],  '').strip()
        domain    = extract_domain(site)
        first, last = parse_name(full_name)

        print(f"[{i:02d}/{len(rows)}] {full_name:<30} {domain}")

        # Основной email (первый вариант = имя.фамилия@домен)
        variants = generate_email_variants(first, last, domain)
        best_email  = variants[0] if variants else ''
        source      = 'generated'
        verify_status = '—'

        # Hunter.io Email Finder (если передан ключ)
        if hunter_key and first and last and domain:
            found = hunter_find(first, last, domain, hunter_key)
            if found:
                best_email = found
                source     = 'hunter_finder'
                print(f"         🎯 Hunter нашёл: {found}")
            time.sleep(delay)  # rate-limit

        # Hunter.io Verifier
        if hunter_key and best_email:
            result = hunter_verify(best_email, hunter_key)
            verify_status = result.get('status', 'unknown')
            score = result.get('score', 0)
            if score:
                verify_status += f" (score={score})"
            time.sleep(delay)

        # SMTP валидация (fallback, если нет Hunter-ключа)
        elif use_smtp and best_email:
            verify_status = smtp_verify(best_email)

        # Обновляем строку
        row['Email ЛПР (сгенерирован)'] = best_email
        row['Email источник']            = source
        row['Все варианты email']        = ' | '.join(variants[:5])  # топ-5
        row['Статус проверки']           = verify_status

        # Также заполняем исходный столбец Email, если он есть и пустой
        if col['email'] and not row.get(col['email'], '').strip():
            row[col['email']] = best_email

    # ── Запись ───────────────────────────────────────────────────────────────
    out_headers = list(headers)
    for c in new_cols:
        if c not in out_headers:
            out_headers.append(c)

    with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=out_headers, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n✅  Результат сохранён → {output_path}")
    print(f"    Новые столбцы: {new_cols}")


# ═════════════════════════════════════════════════════════════════════════════
# 6. CLI
# ═════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Email Enricher: транслитерация + генерация + (опц.) верификация"
    )
    parser.add_argument('--input',      default='russian_it_companies.csv',
                        help='Входной CSV (default: russian_it_companies.csv)')
    parser.add_argument('--output',     default=None,
                        help='Выходной CSV (default: <input>_enriched.csv)')
    parser.add_argument('--hunter-key', default=None,
                        help='API-ключ Hunter.io (https://hunter.io/api-keys)')
    parser.add_argument('--smtp',       action='store_true',
                        help='Включить SMTP-верификацию (работает без API-ключа)')
    parser.add_argument('--delay',      type=float, default=1.2,
                        help='Задержка между запросами к API, сек (default: 1.2)')
    args = parser.parse_args()

    print("=" * 60)
    print("  📧  Email Enricher — B2B база российских IT-компаний")
    print("=" * 60)
    if args.hunter_key:
        print(f"  🔑  Hunter.io: активен")
    elif args.smtp:
        print(f"  🔌  SMTP-верификация: активна")
    else:
        print(f"  ℹ️   Режим: только генерация (без верификации)")
    print("=" * 60 + "\n")

    process_csv(
        input_path  = args.input,
        output_path = args.output,
        hunter_key  = args.hunter_key,
        use_smtp    = args.smtp,
        delay       = args.delay,
    )

    print("\n💡  Советы:")
    print("   • Без ключа Hunter.io: python email_enricher.py --input file.csv")
    print("   • С Hunter.io:         python email_enricher.py --input file.csv --hunter-key KEY")
    print("   • SMTP-проверка:       python email_enricher.py --input file.csv --smtp")
    print("   • Ключ Hunter.io (50 проверок/мес бесплатно): https://hunter.io/api-keys")


if __name__ == '__main__':
    main()
