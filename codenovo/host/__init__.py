"""Host-side services used by the kernel RPC dispatcher."""

from codenovo.host.accelerators import (
    AcceleratorRoutingService,
    LocalAcceleratorService,
)
from codenovo.host.completion import CompletionService
from codenovo.host.credentials import CredentialService
from codenovo.host.data import HostDataService
from codenovo.host.delegation import DelegationService
from codenovo.host.endpoints import EndpointService
from codenovo.host.files import (
    WorkspaceFileService,
    is_credential_path,
    is_secret_path,
)
from codenovo.host.llm import LLMService
from codenovo.host.mcp import MCPService
from codenovo.host.progress import ProgressService
from codenovo.host.remote_capabilities import RemoteCapabilityService
from codenovo.host.remote_science import RemoteScienceService
from codenovo.host.session import SessionControlService
from codenovo.host.skills import SkillService

__all__ = [
    "CompletionService",
    "CredentialService",
    "HostDataService",
    "DelegationService",
    "EndpointService",
    "LLMService",
    "AcceleratorRoutingService",
    "LocalAcceleratorService",
    "MCPService",
    "ProgressService",
    "RemoteCapabilityService",
    "RemoteScienceService",
    "SessionControlService",
    "SkillService",
    "WorkspaceFileService",
    "is_credential_path",
    "is_secret_path",
]
