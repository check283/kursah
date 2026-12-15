# Генератор синтетических данных для PostgreSQL

Учебное приложение по теме генерации данных с заданными статистическими свойствами и ограничениями для СУБД. Приложение создаёт демонстрационные таблицы клиентов и заказов, сравнивает режимы генерации, проверяет ограничения и сохраняет результат в PostgreSQL.

## Возможности

- Три режима: копирование образцов, изменение образцов, изменение с проверкой правил.
- Генерация учебных `customers` и `orders` с первичным и внешним ключами.
- Проверка диапазона возраста, допустимого статуса и положительной суммы.
- Сравнение долей категорий, среднего, медианы и стандартного отклонения.
- Streamlit UI для выбора объёма, режима и сохранения результата в PostgreSQL.
- Создание таблиц только в схеме `synthetic_demo`.

## Запуск в Windows PowerShell

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PGHOST = "localhost"
$env:PGPORT = "5432"
$env:PGDATABASE = "kursach"
$env:PGUSER = "postgres"
$env:PGPASSWORD = "<пароль PostgreSQL>"
streamlit run app.py
```

Подключение можно настроить переменными `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`. Пароль не сохраняется в проекте. Нажатие «Сохранить в PostgreSQL» создаёт/обновляет только таблицы приложения в отдельной схеме `synthetic_demo`.

## CLI

```powershell
python -m src.cli --rows 1000 --mode validated --output output
```

Сгенерированные CSV будут записаны в папку output. Доступные режимы: `copy`, `perturb`, `validated`.
