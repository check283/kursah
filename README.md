## Запуск

### Windows: запуск одной командой

Установите Node.js и Python 3.10 или новее, клонируйте репозиторий и в папке проекта выполните:

```powershell
npm start
```

При первом запуске команда создаст `.venv` и установит зависимости из `requirements.txt`. Затем она запустит приложение; откройте адрес, напечатанный в терминале (обычно `http://localhost:8501`). При следующих запусках установка повторяется только если изменился `requirements.txt`. Для режима обычных CSV PostgreSQL не нужен.

Остановить сервер можно сочетанием `Ctrl+C` в терминале.

### Ручной запуск

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

Для PostgreSQL загрузите JSON-схему, сгенерируйте данные и заполните параметры подключения в разделе PostgreSQL. Пароль вводится в скрытое поле; сначала нажмите «Проверить подключение», затем «Сохранить в PostgreSQL». Для обычной генерации из CSV база данных не нужна.

## CLI

```powershell
python -m src.cli --schema examples/shop.json --seed 42 --output output
```

Команда пишет по одному CSV на каждую таблицу схемы.
