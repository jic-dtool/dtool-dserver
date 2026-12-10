"""Exceptions of dtool-dserver."""


class DServerStorageBrokerError(Exception):
    """Base exception for DServerStorageBroker errors."""
    pass


class DServerAuthenticationError(DServerStorageBrokerError):
    """Authentication error with dserver.

    status_code is the HTTP status of dserver's answer (401: the token was
    rejected, 403: access denied), or None.
    """

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class DServerNotLoggedInError(DServerAuthenticationError):
    """There is no token for the dserver."""
    pass


class DServerDatasetNotFoundError(DServerStorageBrokerError):
    """Dataset not found on dserver."""
    pass


class DServerNotImplementedError(DServerStorageBrokerError):
    """Feature not implemented on dserver or storage backend."""
    pass
