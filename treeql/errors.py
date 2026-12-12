class TreeQLError(Exception):
    """Базовый класс всех ошибок TreeQL."""


class TreeQLConnectionError(TreeQLError):
    """Не удалось подключиться к treeqld (сеть, DNS, таймаут)."""


class TreeQLSyntaxError(TreeQLError):
    """SQL не распарсился (ошибка лексера/парсера)."""


class TreeQLExecutionError(TreeQLError):
    """SQL распарсился, но упал на выполнении (нет таблицы, конфликт и т.п.)."""