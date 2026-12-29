# Общий WPF-стиль IN_TOOL

Единый источник оформления WPF-интерфейсов находится в этом каталоге.
`wpf.xaml` содержит общую светлую палитру и шаблоны кнопок, выпадающих
списков, текстовых полей и заголовков таблиц. Не копируйте их в XAML отдельных
кнопок и не создавайте новый локальный вариант ради цвета или рамки.

## Подключение в новой кнопке

pyRevit добавляет `lib` расширения в пути Python. После загрузки XAML:

```python
from pyrevit import forms
from style import apply_wpf_theme

class Editor(forms.WPFWindow):
    def __init__(self):
        forms.WPFWindow.__init__(self, 'editor.xaml')
        apply_wpf_theme(self)
```

Загрузчик вычисляет путь к словарю рядом с самим модулем, без абсолютных
путей к профилю, введённых вручную. Он подходит для IronPython 2.7 и WPF
на .NET Framework. Вызывайте его в каждом самостоятельном WPF-окне, в том
числе в модальном. Повторный вызов для одного окна не создаёт дубликат.

Обычные `Button`, `TextBox`, `ComboBox`, `ComboBoxItem` и
`DataGridColumnHeader` получают оформление автоматически.
Общий шаблон ComboBox рассчитан на обычный список выбора
(`IsEditable=False`); редактируемому ComboBox нужна отдельная проверенная
вариация с `PART_EditableTextBox`, а не применение этого шаблона вслепую.

Именованные варианты в XAML подключаются через `DynamicResource`, поскольку
словарь загружается после XAML окна:

```xml
<Button Content="Применить" Style="{DynamicResource Primary}"/>
<Button Content="Закрыть" Style="{DynamicResource DialogButton}"/>
<Button Content="Сохранить" Style="{DynamicResource DialogPrimary}"/>
<TextBox Style="{DynamicResource DialogTextBox}"/>
<ComboBox AutomationProperties.Name="Область поиска"/>
```

Общая типографика: `IN_TOOL.Font.Family` и `IN_TOOL.Font.Size`.

Базовые токены: `IN_TOOL.Brush.Window`, `Surface`, `Text`, `ButtonText`,
`Muted`, `Border`, `Accent`, `AccentDark`, `Hover`, `HoverBorder`,
`Selection`, `Header`, `HeaderText`, `HeaderBorder`, `Info`, `Danger`
(для каждого используйте полный префикс). Например:

```xml
<Border Background="{DynamicResource IN_TOOL.Brush.Surface}"
        BorderBrush="{DynamicResource IN_TOOL.Brush.Border}"/>
```

## Правила развития

- Цвета, состояния hover / focus / disabled / selected и общие шаблоны
  меняйте в `wpf.xaml` один раз; проверяйте выпадающие списки и клавиатуру.
- Для различающегося размера используйте именованный Style с BasedOn
  общей основы; не дублируйте ControlTemplate.
- В XAML кнопки оставляйте разметку, привязки данных, обработчики и
  специфичную для задачи компоновку; не переносите бизнес-логику в стиль.
- Не подменяйте системный вид и клавиатурное поведение редактируемых
  контролов без отдельной проверки. Палитра пока светлая; тёмная и
  системная high-contrast палитры не утверждены, не выдавайте их за готовые.
- Новые окна оформляйте общей темой сразу; существующие переносите
  постепенно, с визуальной проверкой каждого сценария.

Пример первого потребителя: редактор таблиц поиска (основное окно,
«Найти и заменить», «Добавить столбец», подтверждения). Проверка:
`tests/lookup_table_wpf_harness.py` (IronPython, реальный WPF и синтетический
Revit API).
