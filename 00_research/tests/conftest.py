import os

from hypothesis import HealthCheck, settings

settings.register_profile("dev", max_examples=100, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("ci", max_examples=1000, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("gate", max_examples=10000, derandomize=True, suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))
