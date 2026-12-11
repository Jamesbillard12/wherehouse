class BackupError(RuntimeError):
    """Base error safe to show in administrative tooling."""


class BackupIntegrityError(BackupError):
    pass


class BackupCompatibilityError(BackupError):
    pass


class BackupCapacityError(BackupError):
    """The backup or restore working filesystem has insufficient space."""


class BackupProviderError(BackupError):
    pass


class BackupDestinationUnavailable(BackupProviderError):
    """A configured destination could not be verified."""


class RestoreSafetyError(BackupError):
    pass
