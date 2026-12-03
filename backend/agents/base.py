"""
BaseAgent

Purpose:
    Abstract base class defining the contract for all agentic AI workflow nodes.
    Every agent in the LangGraph pipeline implements this interface.

Responsibilities:
    - Define standardized run() interface for all agents
    - Enforce state-based communication pattern
    - Enable polymorphic agent execution by SupervisorAgent

Workflow Position:
    BaseAgent is the root contract for all workflow agents:
        SupervisorAgent
        ScenarioAgent
        TestCaseAgent
        EvaluationAgent
        HumanApprovalAgent
        PlaywrightAgent
        ExecutionAgent
        ReportAgent
        RequirementAnalystAgent
        FeatureInventoryAgent
        BacklogCreationAgent
        JiraSyncAgent
        QAStoryAnalyzerAgent
        ExecutionAnalysisAgent
        BugReportingAgent
        QAAutomationOrchestratorAgent

Design Pattern:
    Template Method Pattern - defines skeleton of algorithm in base class,
    delegates specific steps to concrete implementations via run() method.
"""

from abc import ABC, abstractmethod

from backend.models.state import WorkflowState
from backend.services.agent_activity import record_activity


class BaseAgent(ABC):
    """
    Abstract base class for all AI agents in the workflow.
    
    All agents follow a consistent pattern:
    1. Read required data from WorkflowState
    2. Perform agent-specific processing (LLM calls, validations, integrations)
    3. Update only their designated fields in WorkflowState
    4. Return the modified state for the next agent
    """
    
    name: str
    # Short name in the "What the agents are doing" panel; defaults to `name`.
    display_name: str | None = None

    def report(self, state: WorkflowState, message: str, ai: bool = False) -> None:
        """Log a step and show it in the live activity panel.

        The user reads this message: give counts, scores, thresholds and titles,
        never credentials, test data values, record ids or raw exception text.
        Pass ai=True only when the result came from a successful LLM call.
        """
        state.add_log(f"{self.name}: {message}")
        record_activity(self.display_name or self.name, message, ai)

    @staticmethod
    def case_title(state: WorkflowState, test_case_id) -> str:
        """A test case's quoted title for a reported step, which never shows its id."""
        titles = {str(tc.id): tc.title for tc in state.generated_test_cases}
        return f'"{titles.get(str(test_case_id), "Test case")}"'

    @abstractmethod
    def run(self, state: WorkflowState) -> WorkflowState:
        """
        Execute the agent's core logic on the workflow state.
        
        Args:
            state: Current workflow state containing all accumulated context
            
        Returns:
            Updated workflow state with agent-specific modifications
            
        Raises:
            ValueError: If required state preconditions are not met
            
        Implementation Contract:
            - MUST validate required preconditions (e.g., requirement exists)
            - MUST log agent start/completion to state.logs
            - SHOULD only modify fields within agent's responsibility domain
            - MUST NOT modify other agents' output fields
        """
        raise NotImplementedError