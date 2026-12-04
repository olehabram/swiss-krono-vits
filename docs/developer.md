# Інструкція розробника для Windows

Проєкт використовує Python 3.15.2, Django 6.1.3, PostgreSQL 18.6 і Django Templates. Повний
перевірений набір Python-залежностей зафіксовано у `requirements.txt`, Prettier – у
`package-lock.json`. Node.js потрібен для форматування, діаграм та браузерних перевірок, але не для
сервера. Docker і WSL не потрібні.

## Початкове встановлення

У PowerShell відкрийте корінь проєкту:

```powershell
Set-Location "$([Environment]::GetFolderPath('Desktop'))\swiss-krono-vits"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Setup.ps1
```

Параметр `-ExecutionPolicy Bypass` діє тільки в цьому процесі; глобальна політика не змінюється.
`Setup.ps1` перевіряє Python, створює `.venv`, установлює зафіксовані залежності, налаштовує БД,
застосовує міграції та додає навчальні дані. Якщо Python установлено в іншому місці, передайте
`-PythonPath 'повний\шлях\python.exe'`. `-SkipDatabase` установлює лише залежності.

Пароль `postgres` вводиться приховано у локальному терміналі. Його не потрібно надсилати у чат або
зберігати у файлі. Скрипт не змінює цей пароль. Він створює окрему роль `swiss_krono_app` без прав
суперкористувача, створення ролей або баз і чотири окремі бази:

| База                       | Призначення                           |
| -------------------------- | ------------------------------------- |
| `swiss_krono_vits`         | Робота навчального застосунку         |
| `test_swiss_krono_vits`    | Інтеграційні та конкурентні тести     |
| `load_swiss_krono_vits`    | Перевірка швидкодії на 10 000 палетах |
| `restore_swiss_krono_vits` | Пробне відновлення резервної копії    |

Випадковий пароль ролі та окремий `DJANGO_SECRET_KEY` записуються тільки у локальний `.env` із
правами доступу поточного користувача Windows і SYSTEM. Скрипт не перезаписує наявний `.env`, паролі
чи дані. Якщо проєктні БД/роль уже існують, але `.env` втрачений, потрібно відновити власний файл
налаштувань; автоматичного скидання пароля немає.

Для вже встановлених залежностей достатньо:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Setup-Database.ps1
.\.venv\Scripts\python.exe scripts/rename_app.py --database swiss_krono_vits --apply
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py set_demo_passwords
```

`set_demo_passwords` приховано запитує паролі навчальних користувачів `lab`, `driver`, `operator`.
Повторний `seed_demo` не змінює їхніх паролів або вже виконаних складських операцій.

Для ручного встановлення на Python 3.15 у Windows потрібна чиста Python-збірка PyYAML:

```powershell
$env:PYYAML_FORCE_LIBYAML = '0'
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Remove-Item Env:PYYAML_FORCE_LIBYAML
npm.cmd ci
```

Вона не потребує C-компілятора. `Setup.ps1` установлює цю змінну лише на час інсталяції й повертає
попереднє значення після завершення.

## Оновлення бази після перейменування застосунку

Для встановлення, створеного з попереднім пакетом `warehouse`, спочатку зупиніть сервер через
`Ctrl+C` і створіть резервну копію. Перейменування таблиць і службових записів Django потрібно
виконати **до** `manage.py migrate` або запуску нового застосунку:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Backup.ps1
.\.venv\Scripts\python.exe scripts/rename_app.py --database swiss_krono_vits --apply
.\.venv\Scripts\python.exe manage.py migrate
```

Для наявних допоміжних баз зі старою схемою застосуйте той самий перехід перед тестами,
навантаженням або роботою з відновленою базою:

```powershell
.\.venv\Scripts\python.exe scripts/rename_app.py --database test_swiss_krono_vits --apply
.\.venv\Scripts\python.exe scripts/rename_app.py --database load_swiss_krono_vits --apply
.\.venv\Scripts\python.exe scripts/rename_app.py --database restore_swiss_krono_vits --apply
```

Перехід зберігає дані, користувачів і паролі. Для порожньої або вже перейменованої бази скрипт
нічого не змінює. Після відновлення історичної резервної копії зі схемою `warehouse` виконайте
`rename_app.py` для цільової бази після `Restore.ps1`, перед міграціями та запуском застосунку.

## Запуск після перезавантаження

Переконайтеся, що служба PostgreSQL працює, відкрийте корінь проєкту й запустіть:

```powershell
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Адреса: <http://127.0.0.1:8000>. Зупинка – `Ctrl+C` у цьому терміналі. Активація `.venv` не
потрібна. Альтернатива: `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Start.ps1`.

## Перевірки та форматування

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test --keepdb
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_rename_app.py
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m djlint templates --check
npm.cmd run format:check
```

Тести працюють тільки з окремою PostgreSQL-базою `test_swiss_krono_vits`. `--keepdb` потрібний,
оскільки прикладна роль не має `CREATEDB`; підготовка тестової бази виконується під час
налаштування. Не підставляйте робочу базу у `DB_TEST_NAME`. Конкурентні перевірки мають
використовувати незалежні з'єднання з PostgreSQL, а не SQLite.

Для виправлення форматування:

```powershell
.\.venv\Scripts\python.exe -m ruff check . --fix
.\.venv\Scripts\python.exe -m ruff format .
.\.venv\Scripts\python.exe -m djlint templates --reformat
npm.cmd run format
```

Django-шаблони обробляє djLint із профілем Django; Prettier їх ігнорує. Цільова ширина рядка – 100
символів. Після форматування перевірте довгі URL та нерозривні значення вручну.

## Резервне копіювання

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Backup.ps1
```

`pg_dump` створює custom-архів у локальній захищеній папці `backups`, `pg_restore --list` перевіряє
його читабельність, а файл `.sha256` містить контрольну суму. Для кожної дати зберігається одна
копія; повторний запуск того самого дня замінює її лише після успішного створення нового архіву.
Зберігаються останні сім щоденних копій. Видалення стосується лише файлів цього проєкту за точно
визначеним шаблоном у `backups`; інші файли не видаляються. Незавершені `.partial` не вважаються
копіями.

Пароль БД передається дочірньому процесу через тимчасову змінну середовища, а не аргументи
командного рядка. Після завершення її попереднє значення відновлюється. `.env` і `backups` не
входять у Git.

Щоденне завдання Windows:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Register-BackupTask.ps1 -Time 19:00
Get-ScheduledTaskInfo -TaskName 'SwissKronoVits-DailyBackup'
```

Режим S4U не зберігає пароль Windows і дозволяє працювати після виходу користувача із сеансу.
Завдання використовує тільки локальні файли та локальний PostgreSQL. Для його реєстрації Windows
може вимагати запустити PowerShell від імені адміністратора. Наявне стороннє завдання з такою назвою
скрипт не перезаписує. Після реєстрації запускається пробне виконання: перевірте `LastTaskResult=0`
та нову копію в `backups`. Наявність самого скрипту не підтверджує налаштований розклад.

Комп'ютер і PostgreSQL мають бути доступними під час копіювання. `StartWhenAvailable` запускає
пропущене завдання після ввімкнення комп'ютера, проте тривале вимкнення не забезпечує RPO 24 години.
Копія на тому самому диску не захищає від втрати всього диска; для такого сценарію перевірені архіви
потрібно зберігати також на окремому носії з обмеженим доступом.

## Пробне відновлення

Не змінюйте джерело між копіюванням і порівнянням даних. Відновлення дозволене тільки у порожню
окрему базу `restore_swiss_krono_vits`, створену під час налаштування:

```powershell
$archive = Get-ChildItem .\backups\swiss-krono-vits-????-??-??.dump |
  Sort-Object Name -Descending | Select-Object -First 1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Restore.ps1 -Archive $archive.FullName
.\.venv\Scripts\python.exe .\scripts\verify_restore.py
```

Перед записом перевіряються шлях архіву, контрольна сума і порожність цільової бази. Відновлення
виконується однією транзакцією; робоча й тестова бази не очищаються. Повторне відновлення у
непорожню базу відхиляється. Її повторну підготовку виконує адміністратор після перевірки, що там
лише непотрібні результати попереднього тесту; скрипт навмисно не містить автоматичного очищення.

`verify_restore.py` порівнює список таблиць, кількість рядків та SHA-256 їхнього вмісту без
виведення самих даних. Скрипт відновлення показує фактичний час. Ціль SRS – до 30 хвилин для 10 000
палет.

Для окремої навантажувальної бази після її наповнення:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Backup.ps1 -LoadTest
$archive = Get-ChildItem .\backups\swiss-krono-vits-load-????-??-??.dump |
  Sort-Object Name -Descending | Select-Object -First 1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Restore.ps1 -Archive $archive.FullName
.\.venv\Scripts\python.exe .\scripts\verify_restore.py --source load_swiss_krono_vits
```

Навчальні архіви мають окремий префікс `swiss-krono-vits-load-` і не замінюють щоденні робочі копії.
Фактичні результати, версії програм та неперевірені критерії записуються окремо у звіті перевірок.

## Браузерні перевірки та навантаження

Використовуються встановлені Chrome та Edge через Playwright; браузери автоматично не
завантажуються. У першому PowerShell:

```powershell
$env:DB_NAME = 'load_swiss_krono_vits'
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py prepare_qa
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8001 --noreload
```

В іншому PowerShell із кореня проєкту:

```powershell
node scripts/qa_benchmark.mjs
node scripts/qa_browser.mjs
```

Початкова база містить рівно 10 000 палет; `prepare_qa` дозволено лише для `load_swiss_krono_vits`.
Команда створює короткочасні сесії й випадкові паролі окремих QA-користувачів у захищеному
`local/qa-sessions.json`. Робочих користувачів вона не змінює. Файл не потрібно відкривати,
надсилати чи додавати до Git.

Спочатку виконуйте вимірювання, потім сценарії браузерів: сценарії додають свої палети. Повторне
наповнення їх не видаляє; звіт вказує фактичний розмір бази. Повторний `prepare_qa` оновлює лише
QA-паролі й сесії, залишаючи дані на місці. Результати, знімки й PDF зберігаються у
`local/browser-qa/`.

Вимірюються 100 пошуків і 100 карток при 10 паралельних користувачах, від кліку до видимого
результату та двох animation frames. Локальний headless-прогін не замінює людського тестування чи
вимірювання на окремих комп’ютерах мережі.

Після перевірки зупиніть QA-сервер через `Ctrl+C` і приберіть перевизначення бази в тому самому
PowerShell перед звичайним запуском:

```powershell
Remove-Item Env:DB_NAME
```

Для перевірки збереження даних після перезапуску:

```powershell
.\.venv\Scripts\python.exe scripts/verify_restart.py
```

Порт 8002 має бути вільним. Скрипт запускає й завершує тільки власні процеси, двічі перевіряє HTTP
та порівнює свіжі хеші предметних таблиць у режимі читання. Результат –
`local/restart-verification.json`.
