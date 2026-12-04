# swiss krono vits – система обліку складських операцій

Навчальний вебзастосунок для палет декоративного паперу Swiss Krono. Тема №46. Один склад, адресні
палетомісця та лінії ламінату №3, №4, №8. Інтерфейс українською, часовий пояс Europe/Kyiv. Дані
зберігаються у PostgreSQL.

## Що працює

- Ітерація 1 – вхід і три ролі, виробнича картка, лабораторні результати, окремі підтвердження
  аналізів та фізичної бірки, друк і правила готовності.
- Ітерація 2 – приймання, тимчасова зона, адресне розміщення та переміщення, переворот «низу»,
  видача цілої палети, пошук, залишки, історія й видалення помилкових чернеток.
- Ітерація 3 – заявки, виконання й скасування, захист від одночасних конфліктних дій, інтеграційні
  перевірки, засоби резервного копіювання та документація.

Для підготовки матеріалів до захисту використовуйте [протокол від 28.11.2026](docs/test-results.md),
[таблицю простежуваності FR-01–FR-05](docs/traceability.md) та
[сценарій D1 → D3 → D2](docs/demo-defense.md). Попередні вимірювання й перевірки від 05.11.2026
збережено в [історичному протоколі](docs/verification.md).

## Запуск у Windows

Скрипт встановлення вимагає **CPython 3.15.2**. Застосунок використовує Django 6.1.3,
Psycopg/Psycopg Binary 3.3.8 і python-dotenv 1.2.4. Міграції розраховані на PostgreSQL, у проєкті
використовується PostgreSQL 18.6. Повний перелік Python-пакетів, включно з Ruff і djLint,
зафіксовано у [requirements.txt](requirements.txt). Node.js із npm потрібні для Prettier 3.9.10,
Mermaid 12.3.0 і браузерних скриптів Playwright 1.65.0. Версії зафіксовані в
[package.json](package.json) та [package-lock.json](package-lock.json).

Розпакуйте проєкт, відкрийте PowerShell у папці з `manage.py`. Для першого встановлення потрібні
запущена локальна служба PostgreSQL, наявний пароль адміністратора `postgres` і доступ до реєстрів
пакетів. Приклад нижче відкриває папку проєкту на робочому столі Windows.

```powershell
Set-Location -LiteralPath (Join-Path ([Environment]::GetFolderPath('Desktop')) 'swiss-krono-vits')
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Setup.ps1
.\.venv\Scripts\python.exe manage.py set_demo_passwords
```

`Setup.ps1` створює `.venv`, встановлює залежності та за наявності npm виконує `npm.cmd ci`. Скрипт
шукає Python у `%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe`. Для іншого шляху передайте
параметр `-PythonPath` із повним шляхом до інтерпретатора. Під час налаштування БД введіть пароль
`postgres` у приховане запрошення. Скрипт створить захищений локальний `.env` із випадковими
`DB_PASSWORD` і `DJANGO_SECRET_KEY`. Назви полів і зразки значень наведено у
[.env.example](.env.example).

За замовчуванням PostgreSQL слухає `127.0.0.1:5432`. Власником чотирьох баз є роль
`swiss_krono_app`, яка має право входу та не має `SUPERUSER`, `CREATEROLE` або `CREATEDB`.

| Призначення                           | База                       |
| ------------------------------------- | -------------------------- |
| Застосунок, параметр `DB_NAME`        | `swiss_krono_vits`         |
| Тести Django, параметр `DB_TEST_NAME` | `test_swiss_krono_vits`    |
| Браузерні перевірки та вимірювання    | `load_swiss_krono_vits`    |
| Перевірка відновлення копії           | `restore_swiss_krono_vits` |

Якщо залежності вже встановлено, нижче наведено окремі кроки налаштування БД. Повна команда
`Setup.ps1` сама виконує їх до кроку `seed_demo` включно. Для старої інсталяції з пакетом
`warehouse` порядок копіювання та переходу описано в [інструкції розробника](docs/developer.md).

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\Setup-Database.ps1
.\.venv\Scripts\python.exe scripts\rename_app.py --database swiss_krono_vits --apply
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py set_demo_passwords
```

Після перезавантаження Windows достатньо:

```powershell
Set-Location -LiteralPath (Join-Path ([Environment]::GetFolderPath('Desktop')) 'swiss-krono-vits')
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Відкрийте **<http://127.0.0.1:8000>**. Термінал залиште відкритим; зупинка – `Ctrl+C`. Служба
PostgreSQL має працювати. Активувати `.venv` або змінювати глобальну політику PowerShell не
потрібно. Це локальний навчальний сервер.

## Доступ і навчальні дані

| Ім’я       | Роль                    | Основні дії                                         |
| ---------- | ----------------------- | --------------------------------------------------- |
| `lab`      | Лаборант                | Картки до приймання, аналізи, бірки                 |
| `driver`   | Водій автонавантажувача | Приймання, рух, переворот, видача, виконання заявок |
| `operator` | Оператор ламінату       | Пошук, заявки, скасування власних нових заявок      |

`seed_demo` створює три групи Django з таблиці, облікові записи, тимчасову зону, чотири адреси та
три лінії. Команда `set_demo_passwords` запитує паролі приховано. На порожній БД базове наповнення
створює шість навчальних палет, зокрема вже готову до приймання №4420. Повторний запуск зберігає
виконані операції та пропускає номери, які вже існують. Для захисту передбачено окремі навчальні
дані з двома палетами та перевіркою зайнятого 10B перед видачею.
[Інструкція для D1, D3 і D2](docs/demo-defense.md).

Для технічного керування користувачами виконайте
`.\.venv\Scripts\python.exe manage.py createsuperuser` й відкрийте `/admin/`. Адміністративні екрани
палет, заявок та історії доступні тільки для читання; технічний адміністратор не замінює
бізнес-роль.

## Перевірки

Із кореня проєкту виконайте обидва набори. Перший використовує виділену PostgreSQL-базу
`test_swiss_krono_vits`. Параметр `--keepdb` залишає цю базу для повторного запуску, оскільки
прикладна роль не має права створювати бази. Перед запуском перевірте, що `DB_TEST_NAME` вказує саме
на тестову базу. Другий набір перевіряє перетворення назв таблиць та індексів без доступу до бази
даних. Параметри деталізації виводять назву та результат кожного тесту.

```powershell
.\.venv\Scripts\python.exe manage.py test --keepdb --noinput --verbosity 2
.\.venv\Scripts\python.exe -m unittest discover -s scripts -p test_rename_app.py -v
```

Стан моделей, залежностей і форматування перевіряють окремими командами.

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m djlint templates --check
npm.cmd run format:check
```

Браузерні перевірки й вимірювання швидкодії потребують локального Chrome, а для перевірки сумісності
також Edge. Команди підготовки окремої навантажувальної бази та порядок запуску наведено в
[інструкції розробника](docs/developer.md).

## Документація

- [Інструкція користувача та демонстрація](docs/user-guide.md).
- [Встановлення, перевірки, копіювання й відновлення](docs/developer.md).
- [Архітектура](docs/architecture.md) і [Class-, Sequence-, Activity-діаграми](docs/diagrams.md).
- [Діаграма класів і діаграма прецедентів](docs/uml/README.md).
- [Результати від 28.11.2026 та обмеження](docs/test-results.md).
- [SRS](requirements/stage-1.md), [ТЗ](Tech_Zavdannya.md), [backlog](requirements/backlog.md).
- [Ітерації](Iterations.md) та [дорожня карта](docs/roadmap.md).

## Межі першої версії

Видається ціла палета. Повернення виданої палети, інтеграція з BCS, облік рулонів, керування
обладнанням та автоматичні лабораторні формули не реалізуються. Невідомі одиниці позначено «Не
уточнено»; комплектність аналізів не визначає відповідність паперу невідомим виробничим нормативам.
Переворот «низу» є інформаційною подією й не блокує видачу.
