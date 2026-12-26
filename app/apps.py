from django.apps import AppConfig


class SplitConfig(AppConfig):
    name = 'app'

    def ready(self):
        from app.services.fees import load_fees

        load_fees()  # a broken fees.toml must stop the boot, not the first sale
