import os
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
import csv
from openai import OpenAI

# Загружаем API ключ
load_dotenv()

# OpenRouter клиент (совместим с OpenAI SDK)
client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.environ.get("OPENROUTER_API_KEY")
)


def parse_website(url):
    """Парсит главную страницу сайта компании"""
    try:
        headers = {'User-Agent': 'Mozilla/5.0'}
        response = requests.get(url, headers=headers, timeout=10)
        soup = BeautifulSoup(response.text, 'html.parser')

        # Берем текст со страницы (первые 2000 символов)
        text = soup.get_text()[:2000]
        return text
    except Exception as e:
        return f"Ошибка парсинга: {e}"


def get_personalization(company_name, website, website_text):
    """Генерирует персонализацию через Claude (OpenRouter)"""

    prompt = f"""Ты помогаешь составить персонализацию для холодного B2B email.

Компания: {company_name}
Сайт: {website}
Текст с сайта: {website_text}

Задача: найди 1 уникальный конкретный факт о компании (недавнее достижение, проект, технология, особенность бизнеса).

Требования:
- Факт должен быть реальным (из текста сайта)
- 1-2 предложения максимум
- Конкретика, без общих фраз
- Подходит для вставки в cold email

Формат ответа: только сам факт, без лишнего текста."""

    response = client.chat.completions.create(
        model="anthropic/claude-3.5-sonnet",  # Claude через OpenRouter
        messages=[
            {"role": "user", "content": prompt}
        ],
        max_tokens=150
    )

    return response.choices[0].message.content


def process_companies(input_csv='companies.csv', output_csv='companies_personalized.csv'):
    """Обрабатывает CSV с компаниями"""

    results = []

    # Читаем CSV (экспорт из Google Sheets)
    with open(input_csv, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        companies = list(reader)

    # Обрабатываем каждую компанию
    for i, company in enumerate(companies, 1):
        print(f"\n[{i}/{len(companies)}] Обрабатываем: {company['Название компании']}")

        # Парсим сайт
        website_text = parse_website(company['Сайт'])
        print(f"  Сайт распарсен: {len(website_text)} символов")

        # Получаем персонализацию
        personalization = get_personalization(
            company['Название компании'],
            company['Сайт'],
            website_text
        )
        print(f"  Персонализация: {personalization[:100]}...")

        # Добавляем результат
        company['Персонализация'] = personalization
        company['Источник'] = company['Сайт']
        results.append(company)

    # Сохраняем результат
    with open(output_csv, 'w', encoding='utf-8', newline='') as f:
        if results:
            writer = csv.DictWriter(f, fieldnames=results[0].keys())
            writer.writeheader()
            writer.writerows(results)

    print(f"\n✅ Готово! Результат сохранен в {output_csv}")


if __name__ == "__main__":
    process_companies()