"""Константи інтеграції HomeOS."""

DOMAIN = "homeos"

CONF_URL = "url"
CONF_TOKEN = "token"

DEFAULT_URL = "https://api.home-os.pp.ua"
# Як часто оновлюємо перелік обслуговування для кнопок. Дії (сервіси) йдуть одразу.
UPDATE_INTERVAL_MINUTES = 15

SERVICE_CREATE_TASK = "create_task"
SERVICE_ADD_EXPENSE = "add_expense"
SERVICE_ADD_SHOPPING_ITEM = "add_shopping_item"
SERVICE_COMPLETE_MAINTENANCE = "complete_maintenance"
