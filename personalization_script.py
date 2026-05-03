import requests
from bs4 import BeautifulSoup
import csv

def parse_website(url):
    """Парсит главную страницу сайта компании"""
    try:
        headers = {'User-Agent': 'Mozilla/5.0'}
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        text = soup.get_text(separator=" ")[:2000]
        return text
    except Exception as e:
        return f"Ошибка парсинга: {e}"


def get_personalization(company_name, website, website_text):
    """Генерирует персонализацию через локальную LLaMA (Ollama)"""

    prompt = f"""
Ты помогаешь составить персонализацию для холодного B2B email.

Компания: {company_name}
Сайт: {website}
Текст с сайта: {website_text}

Задача: найди 1 уникальный конкретный факт о компании (недавнее достижение, проект, технология, особенность бизнеса).

Требования:
- Факт должен быть реальным (основывайся на тексте сайта)
- 1–2 предложения максимум
- Конкретика, без общих фраз
- Подходит для вставки в cold email
- Пиши по-русски

Формат ответа: только сам факт, без лишнего текста.
"""

    resp = requests.post(
        "http://localhost:11434/api/generate",
        json={
            "model": "llama3",
            "prompt": prompt,
            "stream": False,
        },
        timeout=180
    )
    resp.raise_for_status()
    data = resp.json()
    text = data.get("response", "").strip()
    return text


def process_companies(input_csv='russian_it_companies.csv', output_csv='companies_personalized.csv'):
    """Обрабатывает CSV с компаниями"""

    results = []

    with open(input_csv, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        companies = list(reader)

    for i, company in enumerate(companies, 1):
        print(f"\n[{i}/{len(companies)}] Обрабатываем: {company['Название компании']}")

        website_text = parse_website(company['Сайт'])
        print(f"  Сайт распарсен: {len(website_text)} символов")

        personalization = get_personalization(
            company['Название компании'],
            company['Сайт'],
            website_text
        )
        print(f"  Персонализация: {personalization[:100]}...")

        company['Персонализация'] = personalization
        company['Источник'] = company['Сайт']
        results.append(company)

    with open(output_csv, 'w', encoding='utf-8', newline='') as f:
        if results:
            writer = csv.DictWriter(f, fieldnames=results[0].keys())
            writer.writeheader()
            writer.writerows(results)

    print(f"\n✅ Готово! Результат сохранен в {output_csv}")


if __name__ == "__main__":
    process_companies()
