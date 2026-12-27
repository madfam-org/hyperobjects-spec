"""Draft sheet graphs and report missing pack operations in a stable order."""

_NOT_YET = ("stacks", "pieces", "dielines", "finishes", "artwork", "face_orders", "stocks",
            "pages")


def model_gaps(models: list) -> list[str]:
    """Mandatory gaps shared by strict tracing and exploratory fitting."""
    return [f"the model's {name}: the pack has no node for these yet"
            for name in _NOT_YET if any(getattr(model, name, None) for model in models)]
