# Діаграми реалізованої системи

Відкрийте [локальну галерею SVG](diagrams/index.html) у Chrome або Edge: вона працює без мережі, має
масштабування та прокручування. Окремі файли: [Class](diagrams/class.svg),
[Sequence](diagrams/sequence.svg), [Activity](diagrams/activity.svg).

Редаговані джерела – блоки Mermaid у цьому файлі. Команда `npm run diagrams` перевіряє синтаксис і
створює SVG та копії `.mmd` у `docs/diagrams/`, використовуючи локальний Mermaid і встановлений
Chrome. Після зміни цього документа запустіть команду повторно. GitHub також відображає блоки
безпосередньо у Markdown. Позначення відповідають `swiss_krono_vits/models.py`, `services.py` та
`rules.py`.

## Class Diagram – основні сутності

```mermaid
classDiagram
    class User {
        username
        password
        is_active
    }
    class Group {
        name
    }
    class Pallet {
        number UNIQUE
        decor
        position top_or_bottom
        sheet_count positive_integer
        grammage
        line_speed
        production_operator
        saturation
        moisture
        resin
        bstage
        saturation_unit
        moisture_unit
        resin_unit
        bstage_unit
        state draft_ready_stock_issued
        revision
        lab_revision
        label_revision
        lab_confirmed_at
        label_confirmed_at
        accepted_at
        is_demo
    }
    class Location {
        code UNIQUE
        name
        kind temp_slot_line
    }
    class IssueRequest {
        status new_fulfilled_cancelled
        created_at
        closed_at
    }
    class Operation {
        kind receive_place_move_flip_issue
        occurred_at
        note
    }
    class Rules {
        analysis_reasons(pallet)
        lab_is_current(pallet)
        label_is_current(pallet)
        readiness_reasons(pallet, operation)
    }
    class Services {
        create_pallet(actor, data)
        update_pallet(actor, id, data, revision)
        confirm_lab(actor, id, revision)
        confirm_label(actor, id, revision)
        receive_pallet(actor, id)
        move_pallet(actor, id, location_id)
        issue_pallet(actor, id, line_id, note)
        flip_pallet(actor, id)
        delete_pallet(actor, id, revision)
        create_request(actor, pallet_id, line_id)
        fulfill_request(actor, request_id)
        cancel_request(actor, request_id)
    }
    User "*" -- "*" Group : business roles
    User "1" <-- "*" Pallet : created_by
    User "0..1" <-- "*" Pallet : lab_confirmed_by
    User "0..1" <-- "*" Pallet : label_confirmed_by
    Location "0..1" <-- "*" Pallet : current location
    Location "0..1" <-- "0..1" Pallet : unique occupied slot
    Pallet "1" <-- "*" IssueRequest : pallet
    Location "1" <-- "*" IssueRequest : target_line
    User "1" <-- "*" IssueRequest : created_by
    User "0..1" <-- "*" IssueRequest : closed_by
    Pallet "1" <-- "*" Operation : pallet
    User "1" <-- "*" Operation : actor
    Location "0..1" <-- "*" Operation : from_location
    Location "0..1" <-- "*" Operation : to_location
    IssueRequest "0..1" <-- "0..1" Operation : fulfilled request
    Services ..> Rules : repeat validation
    Services ..> Pallet : atomic changes
    Services ..> IssueRequest : atomic changes
    Services ..> Operation : append history
```

Для однієї палети дозволена щонайбільше одна заявка `new`. `slot` – додатковий унікальний ключ
місткості; у тимчасовій зоні й на лініях він порожній. Стрілки на користувачів і місця представляють
зовнішні ключі з `PROTECT`.

## Sequence Diagram – виконання заявки

```mermaid
sequenceDiagram
    actor Driver as Водій
    participant View as request_action
    participant Service as fulfill_request / _issue
    participant Rules as readiness_reasons
    participant DB as PostgreSQL

    Driver->>View: POST виконати заявку + CSRF
    View->>View: Перевірити сесію й роль водія
    View->>Service: fulfill_request(actor, request_id)
    Service->>Service: Повторно перевірити роль
    Service->>DB: BEGIN – прочитати pallet_id заявки
    Service->>DB: SELECT палета FOR UPDATE
    Service->>DB: SELECT заявка FOR UPDATE
    Note over Service,DB: Однаковий порядок замків для виконання та скасування
    Service->>Service: Перевірити статус new після очікування замка
    Service->>DB: Прочитати відкриту заявку палети під замком
    Service->>Rules: Стан stock, аналізи, бірка, статус заявки
    Rules-->>Service: Усі причини відмови або порожній перелік
    alt Є причина відмови
        Service->>DB: ROLLBACK
        Service-->>View: ValidationError
        View-->>Driver: Зрозумілі причини – дані не змінені
    else Усі перевірки пройдено
        Service->>DB: SELECT лінія №3/4/8 FOR UPDATE
        Service->>DB: Заявка fulfilled, виконавець і час
        Service->>Service: Палета issued, місце = лінія, slot = NULL
        Service->>Service: full_clean моделі
        Service->>DB: Зберегти палету й операцію issue
        alt Усі записи успішні
            Service->>DB: COMMIT
            Service-->>View: Виконана заявка
            View-->>Driver: Повідомлення про успіх і перенаправлення
        else Валідація або запис завершились помилкою
            Service->>DB: ROLLBACK усієї транзакції
            Service-->>View: Помилка, успіх не повідомляється
            View-->>Driver: Операцію не підтверджено
        end
    end
```

Якщо скасування отримало замок першим, виконання після очікування побачить `cancelled` та відмовить
без видачі. Якщо виконання було першим, скасування побачить `fulfilled`. Відкритий статус не може
перейти в обидва кінцеві стани.

## Activity Diagram – від чернетки до видачі

```mermaid
flowchart TD
    A([Початок]) --> B[Лаборант створює чернетку]
    B --> C[Внести готові результати чотирьох аналізів]
    C --> D{Усі значення заповнені й коректні?}
    D -- Ні --> C
    D -- Так --> E[Окремо підтвердити аналізи]
    E --> F[Переглянути й надрукувати остаточну бірку]
    F --> G[Прикріпити фізичну бірку та підтвердити її актуальність]
    G --> H[Готова до приймання]
    H --> I{Змінили надруковані дані?}
    I -- Аналізи або їх одиниці --> C
    I -- Інші поля --> F
    I -- Ні --> J[Водій підтверджує приймання]
    J --> K{Актуальні аналізи, бірка та стан ready?}
    K -- Ні --> R[Відмова з усіма причинами]
    R --> C
    K -- Так --> L[На складі: тимчасова зона]
    L --> M{Потрібне адресне зберігання?}
    M -- Так --> N{Палетомісце вільне під замком?}
    N -- Ні --> O[Відмова; обрати інше місце]
    O --> N
    N -- Так --> P[Розміщення або внутрішнє переміщення]
    P --> Q{Є нова електронна заявка?}
    M -- Ні, пряма подача --> Q
    Q -- Так --> S{Автор скасовує чи водій виконує?}
    S -- Автор скасовує --> T[Заявка скасована; місце й залишки незмінні]
    T --> Q
    S -- Водій виконує --> U[Перевірити готовність і новий статус заявки]
    Q -- Ні --> V[Обрати лінію та вказати підставу паперового замовлення]
    V --> U
    U --> W{Усі правила виконані?}
    W -- Ні --> X[Відмова без часткових змін]
    X --> Q
    W -- Так --> Y[Однією транзакцією: видана, лінія, історія, закриття заявки]
    Y --> Z([Ціла палета видана; у залишках складу не враховується])
```

Переворот «низу» – незалежна інформаційна подія з виконавцем і часом, без зміни місця та залишків.
Його навмисно не вставлено як обов’язковий крок процесу видачі. Редагування виробничої картки після
приймання, повторне приймання, повернення зі стану «Видана» та часткова видача у першій версії
недоступні.
