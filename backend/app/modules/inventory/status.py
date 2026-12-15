def status(days: int, quantity: int) -> str:
    if days < 0:
        return "Просрочено"
    if not quantity:
        return "Нет в наличии"
    return "Истекает" if days <= 3 else "В наличии"
