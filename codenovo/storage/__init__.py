"""Domain repositories behind the compatibility ``Store`` facade."""

from codenovo.storage.actions import ActionLedgerRepository
from codenovo.storage.activation import SessionActivationRepository
from codenovo.storage.agents import AgentProfileRepository
from codenovo.storage.annotations import AnnotationRepository
from codenovo.storage.artifacts import ArtifactRepository
from codenovo.storage.capabilities import CapabilityStateRepository
from codenovo.storage.checkpoint_state import CheckpointStateRepository
from codenovo.storage.connectors import ConnectorRepository
from codenovo.storage.datapro_index import DataProIndexRepository
from codenovo.storage.frames import FrameRepository
from codenovo.storage.kernels import KernelGenerationRepository
from codenovo.storage.memories import MemoryRepository
from codenovo.storage.metadata import (
    CompactionRepository,
    EndpointRepository,
    FolderRepository,
    HostCallRepository,
    NotesRepository,
)
from codenovo.storage.permissions import PermissionRuleRepository
from codenovo.storage.plans import PlanRepository
from codenovo.storage.recovery import RecoveryJournalRepository
from codenovo.storage.rl import RLRepository
from codenovo.storage.settings import SettingsRepository
from codenovo.storage.skills import SkillVersionRepository
from codenovo.storage.snapshots import SessionSnapshotRepository, WorkspaceCAS

__all__ = [
    "ActionLedgerRepository",
    "SessionActivationRepository",
    "AgentProfileRepository",
    "AnnotationRepository",
    "ArtifactRepository",
    "CapabilityStateRepository",
    "CheckpointStateRepository",
    "ConnectorRepository",
    "DataProIndexRepository",
    "FrameRepository",
    "KernelGenerationRepository",
    "MemoryRepository",
    "CompactionRepository",
    "EndpointRepository",
    "FolderRepository",
    "HostCallRepository",
    "NotesRepository",
    "PermissionRuleRepository",
    "PlanRepository",
    "RecoveryJournalRepository",
    "RLRepository",
    "SessionSnapshotRepository",
    "SettingsRepository",
    "SkillVersionRepository",
    "WorkspaceCAS",
]
