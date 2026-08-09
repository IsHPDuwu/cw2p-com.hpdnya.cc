import keyring

SERVICE_NAME = "ClassWidgets.CentralControl"


class CredentialStore:
    def get_token(self, device_id: str) -> str:
        if not device_id:
            return ""
        return keyring.get_password(SERVICE_NAME, device_id) or ""

    def set_token(self, device_id: str, token: str) -> None:
        if not device_id or not token:
            raise ValueError("device_id and token are required")
        keyring.set_password(SERVICE_NAME, device_id, token)

    def delete_token(self, device_id: str) -> None:
        if not device_id:
            return
        try:
            keyring.delete_password(SERVICE_NAME, device_id)
        except keyring.errors.PasswordDeleteError:
            pass
