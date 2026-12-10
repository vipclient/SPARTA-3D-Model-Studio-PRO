# Спецификация формата проекта `.s3dproj` (v1.0)

**Приложение:** SPARTA 3D Model Studio PRO  
**Расширение файла:** `.s3dproj`  
**Контейнер:** ZIP-архив (DEFLATE), с защитой от Path Traversal (`Zip-Slip`) при распаковке.

---

## 1. Структура архива `.s3dproj`

```text
my_skin.s3dproj
├── manifest.json             # Метаданные проекта, пути, настройки, история, список слоёв
├── preview.png               # Превью-миниатюра рендера (PNG RGBA, опционально)
├── model/
│   ├── current.mdl           # Текущее рабочее состояние модели GoldSrc MDL v10
│   ├── currentT.mdl          # Внешние текстуры *T.mdl (если используются моделью)
│   └── source_backup.mdl     # Резервная копия исходной модели (опционально)
└── paint_layers/
    ├── tex_00_layer_00.png   # Растровый RGBA-слой 3D-покраски для текстуры #0
    ├── tex_00_layer_01.png   # Следующий слой на текстуре #0
    └── ...
```

---

## 2. Формат `manifest.json`

```json
{
  "format": "SPARTA_3D_PROJECT",
  "format_version": "1.0",
  "app_version": "1.0.0",
  "saved_at": "2026-11-29T20:30:00",
  "source_mdl_path": "C:/.../v_ak47.mdl",
  "current_mdl_path": "model/current.mdl",
  "validation_profile": "steam_cs16",
  "viewport_state": {
    "view_mode": "textured",
    "selected_skin": 0,
    "selected_seq": 0,
    "selected_body": [0]
  },
  "paint_layers": {
    "0": [
      {
        "name": "Базовый слой",
        "visible": true,
        "opacity": 1.0,
        "blend_mode": "normal",
        "file": "paint_layers/tex_00_layer_00.png"
      }
    ]
  },
  "decals": [],
  "notes": "",
  "history": [
    "Открыт v_ak47.mdl",
    "Применён пресет SPARTA Красно-Золотой"
  ]
}
```

---

## 3. Автосохранение и восстановление после сбоя (Crash Recovery)

- При открытой модели программа каждые 2 минуты сохраняет аварийный снимок в `user_data/autosave/autosave_latest.s3dproj` атомарно (запись во временный `.tmp` с последующей заменой `os.replace`).
- При корректном закрытии окна автосохранение помечается чистым.
- При следующем запуске после аварийного завершения программа предлагает восстановить последний `.s3dproj` со всеми слоями покраски и состоянием модели.

---

## 4. Безопасность чтения

- Перед распаковкой каждого элемента архива проверяется отсутствие абсолютных путей и сегментов `..` (защита от `Zip-Slip`).
- Вложенный `model/current.mdl` проходит через защищённый парсер `parse_mdl()` и валидатор GoldSrc.
