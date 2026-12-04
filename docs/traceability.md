# Простежуваність функціональних вимог

Ідентифікатори й зміст відповідають розділу 2 [технічного завдання](../Tech_Zavdannya.md) та
[SRS](../requirements/stage-1.md). Наведені назви класів і методів дають змогу знайти перевірку у
вихідному коді та в [журналі фінального запуску](evidence/final-django-2026-11-28.log). Літери
позначають вузли [вихідної схеми діяльності](diagrams/activity.mmd).
[Протокол від 28.11.2026](test-results.md).

| ID    | Зміст вимоги                                                                                                                    | Елемент UML                                                                                                 | Реалізація                                                                                         | Автоматичний тест                                                                                                                                                                                                    | Результат запуску                                                                                                                                    | Статус   |
| ----- | ------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| FR-01 | Картка палети. Унікальний номер, додатна ціла кількість аркушів, чотири результати аналізів та їх підтвердження                 | [Класи][class] `Pallet`, `Rules`, `Services`. [Діяльність][activity] B–E                                    | [Pallet][models], [create_pallet, update_pallet, confirm_lab][services], [analysis_reasons][rules] | [PreparationTests.test_minimal_draft_unique_number_and_positive_integer_sheet_count][service-tests], [RequirementCoverageTests.test_missing_each_analysis_prevents_confirmation][requirements-tests]                 | Дубль номера та некоректні кількості відхилено. Пропуск кожного з чотирьох аналізів залишив картку чернеткою.                                        | Пройдено |
| FR-02 | Бірка. Макет із даними картки, позначення чернетки, окреме підтвердження фізичної бірки, скидання після редагування             | [Діяльність][activity] F–I. [Класи][class] `Pallet.label_revision`, `Services.confirm_label`                | [pallet_label][views], [шаблон бірки][label], [confirm_label, update_pallet][services]             | [RequirementCoverageTests.test_confirmed_label_matches_card_and_keeps_physical_confirmation_separate][requirements-tests], [PreparationTests.test_changed_analysis_or_unit_resets_both_confirmations][service-tests] | Бірка відобразила №4420, 100 аркушів і чотири аналізи. Перегляд зберіг порожній час підтвердження бірки. Зміна аналізу скинула обидва підтвердження. | Пройдено |
| FR-03 | Складські операції. Приймання, розміщення на вільній адресі, переміщення, переворот «низу», видача цілої палети та історія руху | [Діяльність][activity] J–P, U–Z. [Класи][class] `Location`, `Operation`                                     | [receive_pallet, move_pallet, flip_pallet, issue_pallet][services], [readiness_reasons][rules]     | [DefenseDemoTests.test_d1_d3_d2][demo-tests], [MovementTests.test_receive_place_move_and_issue_whole_pallet_preserve_history][service-tests]                                                                         | №4421 залишилася у тимчасовій зоні після відмови на 10B. Видано всі 1 000 аркушів №4420. Адресу звільнено, зареєстровано три операції.               | Пройдено |
| FR-04 | Пошук і залишки. Пошук за номером, фільтри за декором, «верх/низ», станом і місцем, підсумки палет та аркушів, перегляд історії | [Класи][class] `Pallet.state`, `sheet_count`, зв’язки з `Location` та `Operation`. [Діяльність][activity] Z | [_pallet_list, stock_list, pallet_detail, history][views]                                          | [RequirementCoverageTests.test_search_filters_and_stock_totals_for_all_states][requirements-tests], [HttpAcceptanceTests.test_totals_cover_all_pages_and_stock_excludes_drafts][http-tests]                          | Запит «442» знайшов №4420 і №4421. У залишках 2 палети, 175 аркушів. Фільтр 10B повернув одну палету, 100 аркушів.                                   | Пройдено |
| FR-05 | Заявки. Одна відкрита заявка на палету, скасування автором, виконання водієм зі звільненням місця та записом історії            | [Послідовність][sequence] `request_action → fulfill_request → _issue`. [Діяльність][activity] S–T, U–Z      | [IssueRequest][models], [create_request, cancel_request, fulfill_request, _issue][services]        | [RequestTests.test_request_fulfillment_is_atomic_whole_pallet_issue][service-tests], [RequestTests.test_cancel_own_new_request_has_no_physical_effect_and_cannot_reopen][service-tests]                              | Виконання оновило заявку, стан палети та історію. Дубль відхилено. Скасування автором залишило палету на складі.                                     | Пройдено |

Для кожного наведеного тесту фінальний журнал містить результат `ok`.

Для FR-03 і FR-05 перевіряється також одночасна робота двох з’єднань PostgreSQL. Одна з двох палет
отримала місце в [PostgreSQLConcurrencyTests.test_two_pallets_cannot_take_same_slot][service-tests].
Одночасне виконання й скасування заявки дало один кінцевий статус у
[PostgreSQLConcurrencyTests.test_fulfill_and_cancel_have_only_one_terminal_transition][service-tests].
На HTTP-рівні перевірено й межі доступу до заявки. П’ять заборонених спроб виконати або скасувати її
повернули 403, після чого автор успішно скасував заявку.
[RequirementCoverageTests.test_request_actions_require_driver_or_author_at_http_boundary][requirements-tests].

Критерії часу пошуку за участю трьох людей, швидкодії у виробничій мережі та роботи фізичного
принтера розглянуто окремо в [протоколі](test-results.md).

[class]: diagrams/class.svg
[activity]: diagrams/activity.svg
[sequence]: diagrams/sequence.svg
[models]: ../swiss_krono_vits/models.py
[services]: ../swiss_krono_vits/services.py
[views]: ../swiss_krono_vits/views.py
[rules]: ../swiss_krono_vits/rules.py
[label]: ../templates/swiss_krono_vits/label.html
[service-tests]: ../swiss_krono_vits/tests/test_services.py
[http-tests]: ../swiss_krono_vits/tests/test_http.py
[requirements-tests]: ../swiss_krono_vits/tests/test_requirements.py
[demo-tests]: ../swiss_krono_vits/tests/test_defense_demo.py
