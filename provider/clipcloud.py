from typing import Any

from dify_plugin import ToolProvider
from dify_plugin.errors.tool import ToolProviderCredentialValidationError

from clipcloud_client import ClipCloudError
from tools.common import make_client


class ClipCloudProvider(ToolProvider):
    def _validate_credentials(self, credentials: dict[str, Any]) -> None:
        """Checks the key with a free request. Nothing is generated or billed."""
        try:
            make_client(credentials).check_key()
        except ClipCloudError as e:
            raise ToolProviderCredentialValidationError(str(e)) from None
