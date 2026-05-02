# Персонализация B2B базы для Polza Agency

## Описание
Скрипт автоматизирует персонализацию cold email кампаний. Собирает уникальные факты о компаниях через парсинг сайтов и AI-анализ (Claude API).

## Технологии
- Python 3.10+
- Claude 3.5 Sonnet API
- BeautifulSoup4 для парсинга
- Google Sheets API

## Установка
```bash
pip install -r requirements.txt
```

## Настройка
1. Создай `.env` файл:

CLAUDE_API_KEY=your_key_here

2. Добавь ссылку на Google Таблицу в `personalization_script.py`

## Запуск
```bash
python personalization_script.py
```

## Автор
Кирилл Пегашев  
Тестовое задание для Polza Agency