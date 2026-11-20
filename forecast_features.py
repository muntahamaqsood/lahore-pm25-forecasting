"""Feature order shared by Ridge training and live forecasts."""
import math
from datetime import timedelta, timezone

HOUR = timedelta(hours=1)
PAKISTAN_TIME = timezone(timedelta(hours=5))


def build_features(input_hour, readings):
    hours = [input_hour, input_hour - HOUR, input_hour - 2 * HOUR]
    if any(hour not in readings for hour in hours):
        return None

    angle = 2 * math.pi * input_hour.astimezone(PAKISTAN_TIME).hour / 24
    return [*(readings[hour] for hour in hours), math.sin(angle), math.cos(angle)]
