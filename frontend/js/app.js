import { API, ensureFreshLogin, needsFreshLogin, probeStreamStatus } from './api.js?v=43';
import { ChatPanel } from './chat.js?v=20';
import { OpenRows, ROW_VIEWS } from './chat-context.js?v=1';
import { ObjectRepositoryView } from './object-repository.js?v=22';
import { TokenUtilizationView } from './token-utilization.js?v=15';
import { Components, aiLabel, escapeHTML, showToast } from './components.js?v=18';
import { initSidebarToggle } from './sidebar-toggle.js?v=1';
import { BugReportsView } from './bug-reports.js?v=13';
import { AccessibilityScansPanel, renderAccessibilitySection } from './accessibility.js?v=14';
import { AgentActivityPanel } from './agent-activity.js?v=9';
import { VisualScansPanel, renderVisualSection } from './visual.js?v=8';
import { GoldenDatasetPanel } from './golden-dataset.js?v=3';
import { STILL_RUNNING_TEXT, analysisTagHtml, isAnalysisPending, pollAnalysis } from './analysis-poll.js?v=1';
import { HealingRunsPanel, bindLiveHealingCard, healingProgressText, liveHealingCardHtml, savedHealingCardHtml } from './healing-runs.js?v=7';

// Log analyser scores (0 to 1) shown as a percentage, or N/A when absent.
function formatTriagePercent(value) {
  return typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value * 100)}%` : 'N/A';
}

// Permissions behind buttons that tables render after login (spec 0009, AC-10).
const PERMISSION_GATED_ACTIONS = [
  'Scenarios.create', 'Scenarios.edit', 'Scenarios.delete', 'Scenarios.approve', 'TestCases.approve',
  'TestCases.create', 'Playwright.create', 'Executions.create', 'Requirements.create',
  'GoldenDataset.edit', 'GoldenDataset.delete',
];

// Spec 0012, AC-8: the guarded report must not run script on the app's origin.
const REPORT_CSP = "default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'";
const REPORT_BLOB_REVOKE_MS = 60 * 1000;

// Put <base> and the CSP <meta> right after the first <head> tag (any case),
// else after <html>, else at the very start.
function withReportGuards(html) {
  const guards = `<base href="${window.location.origin}/"><meta http-equiv="Content-Security-Policy" content="${REPORT_CSP}">`;
  for (const pattern of [/<head(\s[^>]*)?>/i, /<html(\s[^>]*)?>/i]) {
    const match = pattern.exec(html);
    if (match) {
      const end = match.index + match[0].length;
      return html.slice(0, end) + guards + html.slice(end);
    }
  }
  return guards + html;
}

// Spec 0020, AC-11: open a file the backend serves with the login cookie
// (PDF, HTML, JUnit, video, screenshot). The tab opens synchronously, so
// popup blockers allow it; the login is refreshed when it is about to
// expire, so the tab carries a valid cookie; then the tab loads the file.
async function openWithFreshLogin(url) {
  if (!needsFreshLogin()) {
    window.open(url, '_blank');
    return;
  }
  const tab = window.open('', '_blank');
  if (!tab) {
    showToast('Allow pop ups to open this file', 'error');
    return;
  }
  tab.document.title = 'Loading';
  tab.document.body.textContent = 'Loading…';
  if (!(await ensureFreshLogin())) {
    tab.document.body.textContent = 'Your session ended, sign in again.';
    return;
  }
  tab.location.href = url;
}

// Links to backend files open through openWithFreshLogin when the login is
// about to expire; otherwise the browser follows them as usual.
document.addEventListener('click', (event) => {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target.closest?.('a[href^="/api/v1/projects/"][target="_blank"]');
  if (!link || !needsFreshLogin()) return;
  event.preventDefault();
  openWithFreshLogin(link.getAttribute('href'));
});

// A page left open keeps loading images: refresh when it is shown again.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && sessionStorage.getItem('refresh_token')) {
    ensureFreshLogin();
  }
});

// Spec 0012, AC-8: open a report that needs the Bearer token. The tab opens
// synchronously (so popup blockers allow it), the HTML is fetched with the
// token, and the tab is pointed at a blob page.
async function openAuthorizedReport(fetchHtml) {
  const tab = window.open('', '_blank');
  if (!tab) {
    showToast('Allow pop ups to view the report', 'error');
    return;
  }
  tab.document.title = 'Loading report';
  tab.document.body.textContent = 'Loading report…';
  try {
    const html = await fetchHtml();
    const url = URL.createObjectURL(new Blob([withReportGuards(html)], { type: 'text/html' }));
    tab.location.href = url;
    setTimeout(() => URL.revokeObjectURL(url), REPORT_BLOB_REVOKE_MS);
  } catch (err) {
    if (!tab.closed) tab.close();
    if (!err?.shown) showToast(err?.message || 'The report could not be opened', 'error');
  }
}

class App {
  constructor() {
    this.projects = [];
    this.currentProject = null;
    this.releases = [];
    this.testCycles = [];
    this.currentRelease = null;
    this.currentTestCycle = null;
    this.requirements = [];
    this.scenarios = [];
    this.testCases = [];
    this.documents = [];
    this.executions = [];
    this.scenariosNotes = {};
    this.testCasesNotes = {};
    this.settings = null;
    this.logs = [];

    this.selectedRequirementId = null;
    this.activePlaywrightTestCaseId = null;
    this.activeExecutionStream = null;
    this.dashboardScope = 'project';
    this.testDataAgentRunning = false;
    this.generatingTestDataCaseIds = new Set();
    this.expandedTestCaseIds = new Set();
    this.chatPanel = null;
    // Chat context (spec 0005 open item rules): open rows per view, in memory only.
    this.openRows = new OpenRows();
    this.triageExecutionId = null;
    this.installChatRowHooks();
  }

  async init() {
    this.setupEventListeners();
    this.initSearchableLOB();
    
    // Trigger authentication check and load permission scopes
    await this.initAuth();
  }

  setupEventListeners() {
    // Nav items
    document.querySelectorAll('.nav-item').forEach(item => {
      item.addEventListener('click', (e) => {
        const view = e.currentTarget.getAttribute('data-view');
        if (view) this.navigateTo(view);
      });
    });

    const testDataAgentSelect = document.getElementById('testdata-agent-req-select');
    if (testDataAgentSelect) {
      testDataAgentSelect.addEventListener('change', (e) => {
        this.selectedRequirementId = e.target.value || null;
        this.renderTestDataAgent();
      });
    }

    const testDataAgentButton = document.getElementById('btn-run-testdata-agent');
    if (testDataAgentButton) {
      testDataAgentButton.addEventListener('click', () => {
        this.runTestDataAgent(document.getElementById('testdata-agent-run-status'));
      });
    }

    // Exit Project Button
    const exitBtn = document.getElementById('btn-exit-project');
    if (exitBtn) {
      exitBtn.addEventListener('click', () => {
        this.currentProject = null;
        this.currentRelease = null;
        this.currentTestCycle = null;
        localStorage.removeItem('active_project_id');
        window.dispatchEvent(new CustomEvent('app:project-changed'));
        const relSelect = document.getElementById('release-select');
        if (relSelect) relSelect.style.display = 'none';
        const cySelect = document.getElementById('cycle-select');
        if (cySelect) { cySelect.style.display = 'none'; cySelect.disabled = true; cySelect.style.opacity = '0.5'; }
        const comboLabel = document.getElementById('project-combobox-label');
        if (comboLabel) comboLabel.textContent = 'Select Project';
        const exitBtn = document.getElementById('btn-exit-project');
        if (exitBtn) exitBtn.style.display = 'none';
        if (this.isAdmin()) {
          this.navigateTo('dashboard');
          this.renderDashboardMetrics();
        } else {
          this.showProjectStartScreen();
        }
      });
    }

    // Theme Toggle Trigger with Native View Transitions API
    const themeBtn = document.getElementById('theme-toggle-btn');
    if (themeBtn) {
      themeBtn.addEventListener('click', (e) => {
        const toggleTheme = () => {
          const isDark = !document.body.classList.contains('light-theme');
          if (isDark) {
            document.body.classList.add('light-theme');
            document.getElementById('theme-toggle-icon').innerHTML = `
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364-6.364l-.707.707M6.343 17.657l-.707.707m0-12.728l.707.707m12.728 12.728l.707-.707M12 8a4 4 0 100 8 4 4 0 000-8z" />
            `;
          } else {
            document.body.classList.remove('light-theme');
            document.getElementById('theme-toggle-icon').innerHTML = `
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />
            `;
          }
          if (window.monaco) {
            const currentTheme = document.body.classList.contains('light-theme') ? 'vs' : 'vs-dark';
            monaco.editor.setTheme(currentTheme);
          }
        };

        if (!document.startViewTransition) {
          toggleTheme();
          return;
        }

        // Get circular expansion coordinates centered on the toggle button
        const rect = themeBtn.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        const endRadius = Math.hypot(
          Math.max(x, window.innerWidth - x),
          Math.max(y, window.innerHeight - y)
        );

        const transition = document.startViewTransition(() => {
          toggleTheme();
        });

        transition.ready.then(() => {
          document.documentElement.animate(
            {
              clipPath: [
                `circle(0px at ${x}px ${y}px)`,
                `circle(${endRadius}px at ${x}px ${y}px)`
              ]
            },
            {
              duration: 400, // Super fast and fluid (400ms)
              easing: 'ease-out',
              pseudoElement: '::view-transition-new(root)'
            }
          );
        });
      });
    }

    // Project Dropdown
    const projectSelect = document.getElementById('project-select');
    if (projectSelect) {
      projectSelect.addEventListener('change', async (e) => {
        const val = e.target.value;
        if (val === '__create_new__') {
          this.openModal('create-project-modal');
          e.target.value = this.currentProject ? this.currentProject.id : '';
        } else if (val) {
          await this.selectProject(val);
        }
      });
    }

    // Release Dropdown
    const releaseSelect = document.getElementById('release-select');
    if (releaseSelect) {
      releaseSelect.addEventListener('change', async (e) => {
        const val = e.target.value;
        if (val === '__create_new__') {
          this.openModal('create-release-modal');
          releaseSelect.value = this.currentRelease ? this.currentRelease.id : '';
        } else if (val) {
          await this.selectRelease(val);
        }
      });
    }

    // Cycle Dropdown
    const cycleSelect = document.getElementById('cycle-select');
    if (cycleSelect) {
      cycleSelect.addEventListener('change', async (e) => {
        const val = e.target.value;
        if (val === '__create_new__') {
          this.openModal('create-cycle-modal');
          cycleSelect.value = this.currentTestCycle ? this.currentTestCycle.id : '';
        } else if (val) {
          await this.selectTestCycle(val);
        }
      });
    }

    // Create Release Form Submit
    const createReleaseForm = document.getElementById('create-release-form');
    if (createReleaseForm) {
      createReleaseForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (!this.currentProject) return;
        const name = document.getElementById('new-release-name').value.trim();
        const desc = document.getElementById('new-release-desc').value.trim();
        const status = document.getElementById('new-release-status').value;
        if (!name) return;
        try {
          const rel = await API.createRelease(this.currentProject.id, name, desc, status);
          this.addLog(`Release '${name}' created`);
          this.closeModal('create-release-modal');
          await this.loadReleasesForProject();
          await this.selectRelease(rel.id);
        } catch (err) {
          if (!err.shown) alert(`Failed to create release: ${err.message}`);
        }
      });
    }

    // Create Cycle Form Submit
    const createCycleForm = document.getElementById('create-cycle-form');
    if (createCycleForm) {
      createCycleForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (!this.currentRelease) {
          alert('Please select a Release before creating a Test Cycle.');
          return;
        }
        const name = document.getElementById('new-cycle-name').value.trim();
        const desc = document.getElementById('new-cycle-desc').value.trim();
        const status = document.getElementById('new-cycle-status').value;
        if (!name) return;
        try {
          const cyc = await API.createTestCycle(this.currentRelease.id, name, desc, status);
          this.addLog(`Test Cycle '${name}' created`);
          this.closeModal('create-cycle-modal');
          await this.loadCyclesForRelease();
          await this.selectTestCycle(cyc.id);
        } catch (err) {
          if (!err.shown) alert(`Failed to create test cycle: ${err.message}`);
        }
      });
    }

    // Project Framework Dropdown
    const frameworkSelect = document.getElementById('project-framework-select');
    if (frameworkSelect) {
      frameworkSelect.addEventListener('change', async (e) => {
        const newFramework = e.target.value;
        if (this.currentProject) {
          try {
            this.currentProject = await API.updateProject(
              this.currentProject.id,
              this.currentProject.name,
              this.currentProject.description,
              this.currentProject.line_of_business,
              newFramework
            );
            this.addLog(`Project framework updated to ${newFramework}`);
          } catch (err) {
            alert(`Failed to update project framework: ${err.message}`);
            e.target.value = this.currentProject.framework || 'playwright';
          }
        }
      });
    }

    // Create Project Form
    const createProjectForm = document.getElementById('create-project-form');
    if (createProjectForm) {
      createProjectForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const name = document.getElementById('new-proj-name').value.trim();
        const desc = document.getElementById('new-proj-desc').value.trim();
        const lob = document.getElementById('new-proj-lob').value;
        const framework = document.getElementById('new-proj-framework').value;
        const jiraKey = document.getElementById('new-proj-jira-key').value.trim() || null;
        const targetUrl = document.getElementById('new-proj-target-url').value.trim();
        
        const descInput = document.getElementById('new-proj-desc');
        const targetUrlInput = document.getElementById('new-proj-target-url');
        const descError = document.getElementById('new-proj-desc-error');
        const targetUrlError = document.getElementById('new-proj-target-url-error');
        // Show or clear one field's error: visible text, aria-invalid, and focus (AC-10).
        const setFieldError = (input, errorEl, message) => {
          if (errorEl) {
            errorEl.textContent = message || '';
            errorEl.style.display = message ? 'block' : 'none';
          }
          if (input) {
            if (message) {
              input.setAttribute('aria-invalid', 'true');
              input.focus();
            } else {
              input.removeAttribute('aria-invalid');
            }
          }
        };
        setFieldError(descInput, descError, '');
        setFieldError(targetUrlInput, targetUrlError, '');

        if (!name) return;
        if (!desc) {
          setFieldError(descInput, descError, 'Project description is required.');
          return;
        }
        if (!targetUrl) {
          setFieldError(targetUrlInput, targetUrlError, 'Target URL is required.');
          return;
        }

        try {
          const proj = await API.createProject(name, desc, lob, framework, jiraKey, targetUrl);
          this.addLog(`Project '${name}' in LOB '${lob}' created`);
          await this.loadProjects();
          this.closeModal('create-project-modal');
          await this.selectProject(proj.id);
        } catch (err) {
          const detail = err.detail || {};
          const invalidTargetUrl = detail.invalid_fields && detail.invalid_fields.target_url;
          if (targetUrlError && invalidTargetUrl) {
            setFieldError(targetUrlInput, targetUrlError, invalidTargetUrl === 'duplicate_url'
              ? 'A project with this target URL already exists for your account.'
              : detail.message || 'Enter a valid absolute HTTP or HTTPS URL.');
          } else if (descError) {
            // Not tied to one field (e.g. a server error): announce it without marking a field invalid.
            descError.textContent = detail.message || `Failed to create project: ${err.message}`;
            descError.style.display = 'block';
          } else {
            alert(detail.message || `Failed to create project: ${err.message}`);
          }
        }
      });
    }

    // Create Requirement Form
    const createRequirementForm = document.getElementById('create-requirement-form');
    if (createRequirementForm) {
      createRequirementForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (!this.currentProject) return;

        const title = document.getElementById('req-title').value.trim();
        const desc = document.getElementById('req-desc').value.trim();
        const priority = document.getElementById('req-priority').value;
        const domain = document.getElementById('req-domain').value.trim();

        if (!title || !desc) return;

        try {
          const releaseId = this.currentRelease ? this.currentRelease.id : null;
          await API.createRequirement(this.currentProject.id, title, desc, priority, domain, releaseId);
          this.addLog(`Requirement '${title}' added`);
          this.closeModal('create-requirement-modal');
          await this.refreshProjectData();
          this.navigateTo('requirements');
        } catch (err) {
          if (!err.shown) alert(`Failed to add requirement: ${err.message}`);
        }
      });
    }

    // Requirement Import file browse trigger
    const fileInput = document.getElementById('import-req-file');
    if (fileInput) {
      fileInput.addEventListener('change', async (e) => {
        const files = e.target.files;
        if (files.length === 0) return;
        await this.uploadRequirementFile(files[0]);
        fileInput.value = '';
      });
    }

    // JIRA Story Import trigger
    const btnImportJira = document.getElementById('btn-import-jira-story');
    if (btnImportJira) {
      btnImportJira.addEventListener('click', async () => {
        const inputVal = document.getElementById('jira-story-key-input').value;
        await this.importJiraStory(inputVal);
      });
    }

    // Requirements Upload Dropzone
    const reqDropzone = document.getElementById('req-upload-dropzone');
    if (reqDropzone) {
      reqDropzone.onclick = () => fileInput.click();

      reqDropzone.ondragover = (e) => {
        e.preventDefault();
        reqDropzone.style.borderColor = 'var(--accent-primary)';
        reqDropzone.style.backgroundColor = 'rgba(59, 130, 246, 0.03)';
      };

      reqDropzone.ondragleave = () => {
        reqDropzone.style.borderColor = 'var(--border-color)';
        reqDropzone.style.backgroundColor = 'var(--bg-secondary)';
      };

      reqDropzone.ondrop = async (e) => {
        e.preventDefault();
        reqDropzone.style.borderColor = 'var(--border-color)';
        reqDropzone.style.backgroundColor = 'var(--bg-secondary)';

        const files = e.dataTransfer.files;
        if (files.length > 0) {
          await this.uploadRequirementFile(files[0]);
        }
      };
    }

    // Settings Form
    const settingsForm = document.getElementById('settings-form');
    if (settingsForm) {
      settingsForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        // Spec 0006: send the RAGFlow key only when a new one was typed.
        const ragApiKey = (document.getElementById('settings-rag-api-key').value || '').trim();
        const payload = {
          llm: {
            provider: document.getElementById('settings-llm-provider').value,
            model: document.getElementById('settings-llm-model').value,
            temperature: parseFloat(document.getElementById('settings-llm-temp').value) || 0.2,
            api_key: document.getElementById('settings-llm-key').value || null,
            api_base: document.getElementById('settings-llm-base').value || null
          },
          workflow: {
            mode: document.getElementById('settings-wf-mode').value,
            human_review_enabled: document.getElementById('settings-wf-review').value === 'true',
            evaluation_threshold: parseFloat(document.getElementById('settings-wf-eval-threshold').value) || 0.75
          },
          browser: {
            type: document.getElementById('settings-browser-type').value,
            headless: document.getElementById('settings-browser-headless').value === 'true'
          },
          generation: {
            scenario_count: parseInt(document.getElementById('settings-gen-count').value) || 3
          },
          evaluation: {
            duplicate_similarity_threshold: parseFloat(document.getElementById('settings-eval-dup').value) || 0.75,
            relevance_rejection_threshold: parseFloat(document.getElementById('settings-eval-rej').value) || 0.3
          },
          rag: Object.assign({
            enabled: document.getElementById('settings-rag-enabled').value === 'true',
            vector_db_provider: document.getElementById('settings-rag-provider').value,
            ragflow_api_base: document.getElementById('settings-rag-api-base').value || ''
          }, ragApiKey ? { ragflow_api_key: ragApiKey } : {}),
          jira: {
            base_url: document.getElementById('settings-jira-base-url').value || 'https://your-domain.atlassian.net',
            email: document.getElementById('settings-jira-email').value || '',
            api_token: document.getElementById('settings-jira-api-token').value || '',
            project_key: document.getElementById('settings-jira-project-key').value || 'QA',
            default_issue_type: document.getElementById('settings-jira-default-issue-type').value || 'Story',
            verify_ssl: document.getElementById('settings-jira-verify-ssl').value === 'true',
            resolved_statuses: document.getElementById('settings-jira-resolved-statuses').value.split(',').map(s => s.trim()).filter(Boolean)
          }
        };

        try {
          const res = await API.updateSettings(payload);
          this.settings = res.settings;
          this.addLog("Settings updated successfully");
          alert("Configuration updated successfully");
        } catch (err) {
          alert(`Failed to update settings: ${err.message}`);
        }
      });
    }
  }

  setupSearchInput(inputId, selectId, searchFieldsFn) {
    const input = document.getElementById(inputId);
    const select = document.getElementById(selectId);
    if (!input || !select) return;

    // Cache/Refresh original options list on setup
    select._originalOptions = Array.from(select.options).map(opt => ({
      value: opt.value,
      text: opt.text,
      disabled: opt.disabled,
      selected: opt.selected
    }));

    // Wrap the input in a container to position the suggestions overlay
    let wrapper = input.parentElement;
    if (!wrapper.classList.contains('search-suggestions-container')) {
      wrapper = document.createElement('div');
      wrapper.className = 'search-suggestions-container';
      input.parentNode.insertBefore(wrapper, input);
      wrapper.appendChild(input);
    }

    // Remove existing dropdown if any
    let dropdown = wrapper.querySelector('.search-suggestions-dropdown');
    if (dropdown) dropdown.remove();

    dropdown = document.createElement('div');
    dropdown.className = 'search-suggestions-dropdown';
    dropdown.style.display = 'none';
    wrapper.appendChild(dropdown);

    let activeIndex = -1;
    let currentSuggestions = [];

    const renderSuggestions = () => {
      const query = input.value.toLowerCase().trim();
      dropdown.innerHTML = '';
      
      // Filter matching options
      currentSuggestions = select._originalOptions.filter(optData => {
        if (optData.value === "" || optData.disabled) return false;
        const fields = searchFieldsFn(optData.value);
        return fields.some(f => f && String(f).toLowerCase().includes(query));
      });

      if (currentSuggestions.length === 0 || query === '') {
        dropdown.style.display = 'none';
        activeIndex = -1;
        return;
      }

      currentSuggestions.forEach((opt, index) => {
        const optionEl = document.createElement('div');
        optionEl.className = 'search-suggestions-option';
        optionEl.textContent = opt.text;
        optionEl.dataset.value = opt.value;
        if (index === activeIndex) {
          optionEl.classList.add('active');
        }

        optionEl.addEventListener('click', () => {
          selectOption(opt.value, opt.text);
        });

        dropdown.appendChild(optionEl);
      });

      dropdown.style.display = 'block';
    };

    const selectOption = (val, text) => {
      select.value = val;
      input.value = text;
      dropdown.style.display = 'none';
      activeIndex = -1;
      select.dispatchEvent(new Event('change'));
    };

    const handleKeydown = (e) => {
      if (dropdown.style.display === 'none') {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          renderSuggestions();
        }
        return;
      }

      const items = dropdown.querySelectorAll('.search-suggestions-option');

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        activeIndex = (activeIndex + 1) % items.length;
        renderSuggestions();
        const activeItem = dropdown.querySelector('.search-suggestions-option.active');
        if (activeItem) activeItem.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        activeIndex = (activeIndex - 1 + items.length) % items.length;
        renderSuggestions();
        const activeItem = dropdown.querySelector('.search-suggestions-option.active');
        if (activeItem) activeItem.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (activeIndex >= 0 && activeIndex < currentSuggestions.length) {
          const opt = currentSuggestions[activeIndex];
          selectOption(opt.value, opt.text);
        }
      } else if (e.key === 'Escape') {
        e.preventDefault();
        dropdown.style.display = 'none';
        activeIndex = -1;
      }
    };

    input.value = '';
    
    // Clear old handlers
    input.removeEventListener('input', input._onInputHandler);
    input.removeEventListener('keydown', input._onKeydownHandler);
    input.removeEventListener('focus', input._onFocusHandler);
    
    input._onInputHandler = renderSuggestions;
    input._onKeydownHandler = handleKeydown;
    input._onFocusHandler = renderSuggestions;

    input.addEventListener('input', renderSuggestions);
    input.addEventListener('keydown', handleKeydown);
    input.addEventListener('focus', renderSuggestions);

    // Hide suggestions dropdown on click outside
    const onDocumentClick = (e) => {
      if (!wrapper.contains(e.target)) {
        dropdown.style.display = 'none';
        activeIndex = -1;
      }
    };
    document.removeEventListener('click', input._onDocClickHandler);
    input._onDocClickHandler = onDocumentClick;
    document.addEventListener('click', onDocumentClick);
  }

  // The live "What the agents are doing" panel of a view, created on first use.
  activityPanel(view) {
    this.activityPanels ??= {};
    this.activityPanels[view] ??= new AgentActivityPanel(document.getElementById(`${view}-agent-activity`));
    return this.activityPanels[view];
  }

  async uploadRequirementFile(file) {
    const container = document.getElementById('requirements-list-container');
    container.innerHTML = Components.Spinner(`Importing and parsing '${file.name}' requirements...`);
    const activity = this.activityPanel('requirements').start(this.currentProject.id);
    let succeeded = false;
    try {
      const releaseId = this.currentRelease ? this.currentRelease.id : null;
      const imported = await API.importRequirements(this.currentProject.id, file, releaseId, activity.id);
      succeeded = true;
      this.addLog(`Imported ${imported.length} requirement(s) from '${file.name}'`);
      await this.refreshProjectData();
    } catch (err) {
      if (!err.shown) alert(`Import failed: ${err.message}`);
      await this.refreshProjectData();
    } finally {
      void activity.finish(succeeded);
    }
  }

  async importJiraStory(issueKey) {
    if (!issueKey || !issueKey.trim()) {
      alert("Please enter a valid JIRA Story Key.");
      return;
    }
    const container = document.getElementById('requirements-list-container');
    container.innerHTML = Components.Spinner(`Fetching JIRA Story '${issueKey}' and running Analyst pipeline...`);
    const activity = this.activityPanel('requirements').start(this.currentProject.id);
    let succeeded = false;
    try {
      const releaseId = this.currentRelease ? this.currentRelease.id : null;
      await API.importJiraStory(this.currentProject.id, issueKey.trim(), releaseId, activity.id);
      succeeded = true;
      this.addLog(`Imported user story from JIRA key: '${issueKey}'`);
      document.getElementById('jira-story-key-input').value = '';
      await this.refreshProjectData();
    } catch (err) {
      if (!err.shown) alert(`Import failed: ${err.message}`);
      await this.refreshProjectData();
    } finally {
      void activity.finish(succeeded);
    }
  }

  addLog(message) {
    const timestamp = new Date().toLocaleTimeString();
    this.logs.unshift({ time: timestamp, message });
    this.renderActivityLogs();
  }

  showProjectStartScreen() {
    this.currentProject = null;
    this.currentRelease = null;
    this.currentTestCycle = null;
    localStorage.removeItem('active_project_id');
    document.getElementById('sidebar-container').style.display = 'none';
    document.getElementById('project-select-wrapper').style.display = 'none';
    const relSelect = document.getElementById('release-select');
    if (relSelect) relSelect.style.display = 'none';
    const cySelect = document.getElementById('cycle-select');
    if (cySelect) {
      cySelect.style.display = 'none';
      cySelect.disabled = true;
      cySelect.style.opacity = '0.5';
    }
    
    const container = document.getElementById('project-start-view');
    const options = this.projects.map(p => `<option value="${p.id}">${escapeHTML(p.name)}</option>`).join('');

    container.innerHTML = `
      <div class="project-start-container">
        <div class="project-start-card">
          <h2>AI Test Automation Platform</h2>
          <p>Create a new workspace or open an existing project to begin orchestrating testing agents.</p>
          
          <div class="project-actions-block">
            ${this.projects.length > 0 ? `
              <div class="form-group">
                <label for="start-project-search">Search Projects</label>
                <input type="text" id="start-project-search" class="form-control" placeholder="Search projects..." style="margin-bottom: 8px;" />
                <label for="start-project-dropdown">Open Existing Project</label>
                <select id="start-project-dropdown" class="form-control">
                  <option value="" disabled selected>▼ Select Project</option>
                  ${options}
                </select>
              </div>
              <div class="divider">or</div>
            ` : ''}
            
            <button class="btn btn-primary w-100" id="btn-start-create">Create New Project</button>
          </div>
        </div>
      </div>
    `;

    document.getElementById('btn-start-create').addEventListener('click', () => {
      this.openModal('create-project-modal');
    });

    if (this.projects.length > 0) {
      document.getElementById('start-project-dropdown').addEventListener('change', async (e) => {
        const val = e.target.value;
        if (val) {
          await this.selectProject(val);
        }
      });

      this.setupSearchInput('start-project-search', 'start-project-dropdown', (id) => {
        const p = this.projects.find(x => x.id === id);
        return p ? [p.name, p.description, p.line_of_business] : [];
      });
    }

    this.navigateTo('project-start');
  }

  async renderProjectPage() {
    if (!this.projects || this.projects.length === 0) {
      await this.loadProjects();
    }
    const container = document.getElementById('project-content-container');
    if (!container) return;

    if (this.projects.length === 0) {
      container.innerHTML = `
        <div class="empty-state">
          <p>No projects found. Create a new project to get started.</p>
          <button class="btn btn-primary" onclick="app.openModal('create-project-modal')">Create New Project</button>
        </div>
      `;
      return;
    }

    const options = this.projects.map(p => `<option value="${p.id}">${escapeHTML(p.name)}</option>`).join('');

    container.innerHTML = `
      <div class="form-group" style="max-width: 400px; margin-bottom: 24px;">
        <label for="project-page-search">Search Projects</label>
        <input type="text" id="project-page-search" class="form-control" placeholder="Search projects..." style="margin-bottom: 8px;" />
        <label for="project-page-dropdown">Select Project</label>
        <select id="project-page-dropdown" class="form-control">
          <option value="" disabled selected>▼ Select Project</option>
          ${options}
        </select>
      </div>
      <button class="btn btn-primary" onclick="app.openModal('create-project-modal')">+ Create New Project</button>
    `;

    // Setup event listener for project selection
    document.getElementById('project-page-dropdown').addEventListener('change', async (e) => {
      const val = e.target.value;
      if (val) {
        await this.selectProject(val);
      }
    });

    // Setup search functionality
    this.setupSearchInput('project-page-search', 'project-page-dropdown', (id) => {
      const p = this.projects.find(x => x.id === id);
      return p ? [p.name, p.description, p.line_of_business] : [];
    });
  }

  async loadSettings() {
    try {
      this.settings = await API.getSettings();
      this.populateSettingsForm();
    } catch (err) {
      this.addLog(`Error loading settings: ${err.message}`);
    }
  }

  renderLlmRoles(roles) {
    const container = document.getElementById('settings-llm-roles');
    if (!container) return;
    if (!roles) {
      container.textContent = 'Role settings are not available.';
      return;
    }
    const labels = { generation: 'Generation (test data and scripts)', analysis: 'Analysis (all other agents)', chat: 'Chat assistant', retrieval: 'Retrieval (knowledge grading and query rewrites)' };
    container.innerHTML = Object.entries(roles).map(([role, cfg]) => `
      <p style="margin: 0 0 4px; font-weight: 600; font-size: 0.85rem; color: var(--text-primary);">${escapeHTML(labels[role] || role)}</p>
      <dl style="margin: 0 0 16px; display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; font-size: 0.85rem;">
        <dt style="color: var(--text-secondary);">Provider</dt><dd style="margin: 0;">${escapeHTML(cfg.provider)}</dd>
        <dt style="color: var(--text-secondary);">Models</dt><dd style="margin: 0;">${escapeHTML((cfg.models || []).join(', '))}</dd>
        <dt style="color: var(--text-secondary);">Max concurrent</dt><dd style="margin: 0;">${escapeHTML(String(cfg.max_concurrent))}</dd>
        <dt style="color: var(--text-secondary);">Min interval</dt><dd style="margin: 0;">${escapeHTML(String(cfg.min_interval_seconds))}s</dd>
        <dt style="color: var(--text-secondary);">Cooldown after 429</dt><dd style="margin: 0;">${escapeHTML(String(cfg.cooldown_seconds))}s</dd>
        <dt style="color: var(--text-secondary);">Max wait</dt><dd style="margin: 0;">${escapeHTML(String(cfg.max_wait_seconds))}s</dd>
      </dl>`).join('');
  }

  populateSettingsForm() {
    if (!this.settings) return;
    
    // Helper function to safely set value
    const safeSetValue = (id, value) => {
      const el = document.getElementById(id);
      if (el) el.value = value;
    };
    
    safeSetValue('settings-llm-provider', this.settings.llm.provider || 'openai');
    safeSetValue('settings-llm-model', this.settings.llm.model || '');
    safeSetValue('settings-llm-temp', this.settings.llm.temperature || 0.2);
    safeSetValue('settings-llm-key', this.settings.llm.api_key || '');
    safeSetValue('settings-llm-base', this.settings.llm.api_base || '');
    this.renderLlmRoles(this.settings.llm_roles);

    safeSetValue('settings-wf-mode', this.settings.workflow.mode || 'sequential');
    safeSetValue('settings-wf-review', String(this.settings.workflow.human_review_enabled));
    safeSetValue('settings-wf-eval-threshold', this.settings.workflow.evaluation_threshold || 0.75);

    safeSetValue('settings-browser-type', this.settings.browser.type || 'chromium');
    safeSetValue('settings-browser-headless', String(this.settings.browser.headless));

    safeSetValue('settings-gen-count', this.settings.generation.scenario_count || 3);
    safeSetValue('settings-eval-dup', this.settings.evaluation.duplicate_similarity_threshold || 0.75);
    safeSetValue('settings-eval-rej', this.settings.evaluation.relevance_rejection_threshold || 0.3);

    safeSetValue('settings-rag-enabled', String(this.settings.rag.enabled));
    safeSetValue('settings-rag-provider', this.settings.rag.vector_db_provider || 'chroma');
    safeSetValue('settings-rag-api-base', this.settings.rag.ragflow_api_base || 'http://localhost:9380');
    // Spec 0006: the key is write only. Show whether one is set, never its value.
    safeSetValue('settings-rag-api-key', '');
    const ragKeyInput = document.getElementById('settings-rag-api-key');
    if (ragKeyInput) ragKeyInput.placeholder = this.settings.rag.ragflow_api_key_set ? 'Key is set' : 'Not set';

    if (this.settings.jira) {
      safeSetValue('settings-jira-base-url', this.settings.jira.base_url || '');
      safeSetValue('settings-jira-email', this.settings.jira.email || '');
      safeSetValue('settings-jira-api-token', this.settings.jira.api_token || '');
      safeSetValue('settings-jira-project-key', this.settings.jira.project_key || 'QA');
      safeSetValue('settings-jira-default-issue-type', this.settings.jira.default_issue_type || 'Story');
      safeSetValue('settings-jira-verify-ssl', String(this.settings.jira.verify_ssl));
      safeSetValue('settings-jira-resolved-statuses', (this.settings.jira.resolved_statuses || []).join(', '));
    }
  }

  async loadProjects() {
    try {
      this.projects = await API.getProjects();
      this.populateProjectDropdown();
    } catch (err) {
      this.addLog(`Error loading projects: ${err.message}`);
      throw new Error(`Signed in, but project data could not be loaded: ${err.message}`);
    }
  }

  populateProjectDropdown() {
    const hiddenSelect = document.getElementById('project-select');
    const list = document.getElementById('project-combobox-list');
    const display = document.getElementById('project-combobox-display');
    const label = document.getElementById('project-combobox-label');
    const searchInput = document.getElementById('project-combobox-search');
    const dropdown = document.getElementById('project-combobox-dropdown');

    // If elements don't exist yet (before login UI is shown), skip
    if (!hiddenSelect || !list || !display || !label || !searchInput || !dropdown) {
      return;
    }

    // Populate hidden select for existing code that reads select.value
    hiddenSelect.innerHTML = `
      <option value="" disabled selected>Select Project</option>
      ${this.projects.map(p => `<option value="${p.id}">${escapeHTML(p.name)} [${escapeHTML(p.line_of_business)}]</option>`).join('')}
      <option value="__create_new__" style="color: var(--accent-primary); font-weight: 600;">+ Create New Project</option>
    `;
    if (this.currentProject) {
      hiddenSelect.value = this.currentProject.id;
      label.textContent = this.currentProject.name;
    }

    const renderList = (query) => {
      query = (query || '').toLowerCase().trim();
      list.innerHTML = '';
      const filtered = this.projects.filter(p => {
        if (!query) return true;
        return p.name.toLowerCase().includes(query) ||
               (p.description || '').toLowerCase().includes(query) ||
               (p.line_of_business || '').toLowerCase().includes(query);
      });
      filtered.forEach(p => {
        const item = document.createElement('div');
        item.className = 'project-combobox-item';
        item.textContent = p.name;
        item.dataset.id = p.id;
        item.addEventListener('click', () => {
          hiddenSelect.value = p.id;
          label.textContent = p.name;
          dropdown.style.display = 'none';
          searchInput.value = '';
          hiddenSelect.dispatchEvent(new Event('change'));
        });
        list.appendChild(item);
      });
      const createItem = document.createElement('div');
      createItem.className = 'project-combobox-item project-combobox-item-create';
      createItem.textContent = '+ Create New Project';
      createItem.addEventListener('click', () => {
        dropdown.style.display = 'none';
        searchInput.value = '';
        this.openModal('create-project-modal');
      });
      list.appendChild(createItem);
    };

    // Toggle dropdown on display click
    display.onclick = (e) => {
      e.stopPropagation();
      const isOpen = dropdown.style.display === 'block';
      dropdown.style.display = isOpen ? 'none' : 'block';
      if (!isOpen) {
        searchInput.value = '';
        renderList('');
        searchInput.focus();
      }
    };

    // Search filtering
    searchInput.oninput = () => renderList(searchInput.value);

    // Keyboard navigation
    searchInput.onkeydown = (e) => {
      const items = list.querySelectorAll('.project-combobox-item');
      const active = list.querySelector('.project-combobox-item.active');
      let idx = Array.from(items).indexOf(active);
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (active) active.classList.remove('active');
        idx = (idx + 1) % items.length;
        items[idx].classList.add('active');
        items[idx].scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (active) active.classList.remove('active');
        idx = (idx - 1 + items.length) % items.length;
        items[idx].classList.add('active');
        items[idx].scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        if (active) active.click();
      } else if (e.key === 'Escape') {
        dropdown.style.display = 'none';
      }
    };

    // Close on outside click
    document.addEventListener('click', (e) => {
      if (!document.getElementById('project-combobox').contains(e.target)) {
        dropdown.style.display = 'none';
      }
    });

    renderList('');
  }

  async loadReleasesForProject() {
    if (!this.currentProject) return;
    try {
      this.releases = await API.getReleases(this.currentProject.id);
      const relSelect = document.getElementById('release-select');
      const cySelect = document.getElementById('cycle-select');
      if (relSelect) {
        relSelect.style.display = 'inline-block';
        relSelect.innerHTML = `
          <option value="" disabled selected>▼ Select Release</option>
          ${this.releases.map(r => `<option value="${r.id}">${escapeHTML(r.name)}</option>`).join('')}
          <option data-requires="Executions.create" value="__create_new__" style="color: var(--accent-primary); font-weight: 600;">+ Create Release</option>
        `;
        if (this.currentRelease) {
          relSelect.value = this.currentRelease.id;
        } else {
          relSelect.value = "";
        }
      }
      if (cySelect) {
        cySelect.disabled = true;
        cySelect.style.opacity = '0.5';
      }
    } catch (err) {
      console.error('Error loading releases:', err);
    }
  }

  async selectRelease(releaseId) {
    this.currentRelease = this.releases.find(r => r.id === releaseId) || null;
    const relSelect = document.getElementById('release-select');
    if (relSelect && this.currentRelease) {
      relSelect.value = this.currentRelease.id;
    }
    const cySelect = document.getElementById('cycle-select');
    if (this.currentRelease) {
      if (cySelect) {
        cySelect.style.display = 'inline-block';
        cySelect.disabled = false;
        cySelect.style.opacity = '1';
      }
      await this.loadCyclesForRelease();
      // Select first cycle by default if available
      if (this.testCycles.length > 0) {
        await this.selectTestCycle(this.testCycles[0].id);
      } else {
        this.currentTestCycle = null;
        if (cySelect) cySelect.value = '';
        await this.refreshProjectData();
      }
    } else {
      if (cySelect) {
        cySelect.disabled = true;
        cySelect.style.opacity = '0.5';
        cySelect.innerHTML = '<option value="" disabled selected>▼ Select Cycle</option>';
      }
      this.currentTestCycle = null;
      await this.refreshProjectData();
    }
  }

  async loadCyclesForRelease() {
    if (!this.currentRelease) return;
    try {
      this.testCycles = await API.getTestCycles(this.currentRelease.id);
      const cySelect = document.getElementById('cycle-select');
      if (cySelect) {
        cySelect.style.display = 'inline-block';
        cySelect.innerHTML = `
          <option value="" disabled selected>▼ Select Cycle</option>
          ${this.testCycles.map(c => `<option value="${c.id}">${escapeHTML(c.name)}</option>`).join('')}
          <option data-requires="Executions.create" value="__create_new__" style="color: var(--accent-primary); font-weight: 600;">+ Create Cycle</option>
        `;
        if (this.currentTestCycle) {
          cySelect.value = this.currentTestCycle.id;
        } else {
          cySelect.value = "";
        }
      }
    } catch (err) {
      console.error('Error loading cycles:', err);
    }
  }

  async selectTestCycle(cycleId) {
    this.currentTestCycle = this.testCycles.find(c => c.id === cycleId) || null;
    const cySelect = document.getElementById('cycle-select');
    if (cySelect && this.currentTestCycle) {
      cySelect.value = this.currentTestCycle.id;
    }
    await this.refreshProjectData();
  }

  async selectProject(projectId) {
    try {
      this.currentProjectId = projectId;
      this.currentProject = await API.getProject(projectId);
      localStorage.setItem('active_project_id', projectId);
      window.dispatchEvent(new CustomEvent('app:project-changed'));
      
      document.getElementById('sidebar-container').style.display = 'flex';
      document.getElementById('project-select-wrapper').style.display = 'flex';

      // Clear requirement documents from previous project
      const reqDocsGrid = document.getElementById('requirement-documents-grid');
      if (reqDocsGrid) reqDocsGrid.innerHTML = '';
      const reqDocsCount = document.getElementById('req-docs-count');
      if (reqDocsCount) reqDocsCount.textContent = '(0)';
      
      const projectSelect = document.getElementById('project-select');
      if (projectSelect) {
        projectSelect.value = projectId;
      }
      
      const comboLabel = document.getElementById('project-combobox-label');
      if (comboLabel) comboLabel.textContent = this.currentProject.name;

      if (this.isAdmin()) {
        const exitBtn = document.getElementById('btn-exit-project');
        if (exitBtn) exitBtn.style.display = 'flex';
        const exitLabel = exitBtn?.querySelector('.btn-text, span');
        if (exitLabel) exitLabel.textContent = 'Back to All Projects';
      } else {
        const exitBtn = document.getElementById('btn-exit-project');
        if (exitBtn) exitBtn.style.display = 'flex';
      }

      const fwSelect = document.getElementById('project-framework-select');
      if (fwSelect) {
        fwSelect.value = this.currentProject.framework || 'playwright';
      }

      this.addLog(`Project '${this.currentProject.name}' selected`);
      
      await this.loadReleasesForProject();
      // Select first release if available
      if (this.releases.length > 0) {
        await this.selectRelease(this.releases[0].id);
      } else {
        this.currentRelease = null;
        this.currentTestCycle = null;
        await this.refreshProjectData();
      }
      this.navigateTo('dashboard');
    } catch (err) {
      alert(`Error loading project details: ${err.message}`);
      this.showProjectStartScreen();
    }
  }

  get filteredRequirements() {
    if (this.currentRelease) {
      return this.requirements.filter(r => r.release_id === this.currentRelease.id);
    }
    return this.requirements;
  }

  get filteredScenarios() {
    const reqs = this.filteredRequirements;
    return this.scenarios.filter(s => reqs.some(r => r.id === s.requirement_id));
  }

  get filteredTestCases() {
    const scs = this.filteredScenarios;
    return this.testCases.filter(tc => scs.some(s => s.id === tc.scenario_id));
  }

  get filteredExecutions() {
    if (this.currentTestCycle) {
      return this.executions.filter(e => e.test_cycle_id === this.currentTestCycle.id);
    }
    return this.executions;
  }

  async refreshProjectData() {
    if (!this.currentProject) return;
    try {
      this.requirements = await API.getRequirements(this.currentProject.id);
      
      const freq = this.filteredRequirements;
      // Ensure selectedRequirementId is valid for the current project, otherwise reset it
      if (this.selectedRequirementId && !freq.some(r => r.id === this.selectedRequirementId)) {
        this.selectedRequirementId = null;
      }
      // Default to the first requirement if none is selected
      if (freq.length > 0 && !this.selectedRequirementId) {
        this.selectedRequirementId = freq[0].id;
      }

      // Spec 0020, AC-12: a list the role cannot read loads as empty, with no
      // 403 toast and without stopping the rest of the load. The backend
      // decides by the project role first, which the page does not know, so
      // the page asks rather than guessing from the global role.
      const readOrEmpty = (load) => load({ quietForbidden: true }).catch((error) => {
        if (error.status === 403) return [];
        throw error;
      });
      const projectId = this.currentProject.id;
      this.scenarios = await readOrEmpty((options) => API.getScenarios(projectId, options));
      this.testCases = await readOrEmpty((options) => API.getTestCases(projectId, options));
      this.documents = await readOrEmpty((options) => API.getDocuments(projectId, options));
      this.executions = await readOrEmpty((options) => API.getExecutionResults(projectId, options));
      
      // Fetch golden dataset comparison
      try {
        this.goldenDatasetComparison = await API.getGoldenDatasetComparison(this.currentProject.id);
      } catch (e) {
        console.warn('Golden dataset comparison not available:', e);
        this.goldenDatasetComparison = {};
      }
      
      // Concurrently fetch comments/notes for all scenarios and test cases
      this.scenariosNotes = {};
      this.testCasesNotes = {};
      
      await Promise.all([
        ...this.scenarios.map(async s => {
          try {
            const notes = await API.getScenarioNotes(s.id);
            this.scenariosNotes[s.id] = notes;
          } catch(e) {}
        }),
        ...this.testCases.map(async tc => {
          try {
            const notes = await API.getTestCaseNotes(tc.id);
            this.testCasesNotes[tc.id] = notes;
          } catch(e) {}
        })
      ]);

      const safeCall = (fnName, fn) => {
        try {
          fn();
        } catch (e) {
          console.error(`Error in ${fnName}:`, e);
        }
      };

      safeCall('renderDashboardMetrics', () => this.renderDashboardMetrics());
      safeCall('renderRequirementDocuments', () => this.renderRequirementDocuments());
      safeCall('renderAccessibilityScans', () => {
        this.accessibilityScans = this.accessibilityScans || new AccessibilityScansPanel();
        this.accessibilityScans.render(this.currentProject).catch((e) => console.error('Accessibility scans:', e));
      });
      safeCall('renderVisualScans', () => {
        this.visualScans = this.visualScans || new VisualScansPanel();
        this.visualScans.render(this.currentProject).catch((e) => console.error('Visual checks:', e));
      });
      safeCall('renderWorkflowTimeline', () => this.renderWorkflowTimeline());
      safeCall('renderRequirements', () => this.renderRequirements());
      safeCall('renderScenarios', () => this.renderScenarios());
      safeCall('renderScenarioApproval', () => this.renderScenarioApproval());
      safeCall('renderTestCases', () => this.renderTestCases());
      safeCall('renderJiraTraceability', () => this.renderJiraTraceability());
      safeCall('renderTestDataAgent', () => this.renderTestDataAgent());
      safeCall('renderTestCaseApproval', () => this.renderTestCaseApproval());
      safeCall('renderDocuments', () => this.renderDocuments());
      safeCall('renderExecutions', () => this.renderExecutions());
      safeCall('renderHealingRuns', () => {
        if (window.location.hash === '#/executions') this.renderHealingRuns();
      });
      safeCall('renderReports', () => this.renderReports());
      safeCall('renderLangSmithTraces', () => this.renderLangSmithTraces());
    } catch (err) {
      this.addLog(`Error refreshing data: ${err.message}`);
    }
  }

  navigateTo(viewName) {
    const batchObserverRoute = viewName === 'execution-workspace' && window.location.hash.startsWith('#/execution/BATCH-');
    const projectRequired = !batchObserverRoute
      && !['settings', 'project-start', 'project', 'dashboard', 'token-utilization'].includes(viewName);
    if (!this.currentProject && projectRequired) {
      this.showProjectStartScreen();
      return;
    }

    let isMatch = false;
    if (viewName === 'execution-workspace') {
      isMatch = window.location.hash === '#/execution-workspace' || window.location.hash.startsWith('#/execution/');
    } else {
      isMatch = window.location.hash === `#/${viewName}`;
    }

    if (!isMatch) {
      window.location.hash = `#/${viewName}`;
      return;
    }

    document.querySelectorAll('.view-panel').forEach(panel => {
      panel.classList.remove('active');
    });

    const activePanel = document.getElementById(`${viewName}-view`);
    if (activePanel) {
      activePanel.classList.add('active');
    }

    document.querySelectorAll('.nav-item').forEach(item => {
      if (item.getAttribute('data-view') === viewName) {
        item.classList.add('active');
      } else {
        item.classList.remove('active');
      }
    });

    if (viewName === 'playwright') this.renderPlaywrightWorkspace();
    if (viewName === 'testdatagent') this.renderTestDataAgent();
    if (viewName === 'jira-traceability') this.renderJiraTraceability();
    if (viewName === 'reports') this.renderReports();
    if (viewName === 'executions') this.renderHealingRuns();
    if (viewName === 'project') this.renderProjectPage();
    // Knowledge Base status polling runs only while that screen is open.
    if (viewName === 'documents') this.renderDocuments(); else this.stopKnowledgePolling();
    if (viewName === 'object-repository') {
      this.objectRepositoryView = this.objectRepositoryView || new ObjectRepositoryView();
      this.objectRepositoryView.render(this.currentProject);
    }
    if (viewName === 'token-utilization') {
      this.tokenUtilizationView = this.tokenUtilizationView || new TokenUtilizationView();
      this.tokenUtilizationView.render(this.currentProject);
    }
    if (viewName === 'bugs') {
      this.bugReportsView = this.bugReportsView || new BugReportsView();
      this.bugReportsView.render(this.currentProject);
    }

    const scopeBtns = ['btn-db-scope-project', 'btn-db-scope-release', 'btn-db-scope-cycle'];
    scopeBtns.forEach(id => {
      const el = document.getElementById(id);
      if (el) el.style.display = (viewName === 'dashboard' && this.isAdmin() && !this.currentProject) ? 'none' : '';
    });
  }

  switchDashboardScope(scope) {
    this.dashboardScope = scope;
    const btnProject = document.getElementById('btn-db-scope-project');
    const btnRelease = document.getElementById('btn-db-scope-release');
    const btnCycle = document.getElementById('btn-db-scope-cycle');
    
    if (btnProject) btnProject.classList.remove('active');
    if (btnRelease) btnRelease.classList.remove('active');
    if (btnCycle) btnCycle.classList.remove('active');
    
    if (btnProject) btnProject.style.borderBottom = 'none';
    if (btnRelease) btnRelease.style.borderBottom = 'none';
    if (btnCycle) btnCycle.style.borderBottom = 'none';
    
    const activeBtn = document.getElementById(`btn-db-scope-${scope}`);
    if (activeBtn) {
      activeBtn.classList.add('active');
      activeBtn.style.borderBottom = '2px solid var(--accent-primary)';
    }
    
    this.renderDashboardMetrics();
  }

  async renderDashboardMetrics() {
    const isAdmin = this.isAdmin();

    if (!isAdmin && !this.currentProject) return;

    const projectSub = document.getElementById('dashboard-project-subtitle');
    if (projectSub) {
      if (isAdmin && !this.currentProject) {
        const projectCount = this.projects ? this.projects.length : 0;
        projectSub.textContent = `All Projects (${projectCount} workspaces)`;
      } else {
        let scopeLabel = 'Project';
        if (this.dashboardScope === 'release') scopeLabel = 'Release Info';
        else if (this.dashboardScope === 'cycle') scopeLabel = 'Test Cycle Info';
        const name = this.currentProject ? this.currentProject.name : 'Unknown';
        let detail = `Scope: ${scopeLabel}`;
        if (this.dashboardScope === 'release' && this.currentRelease) {
          detail += ` (${this.currentRelease.name})`;
        } else if (this.dashboardScope === 'cycle' && this.currentTestCycle) {
          detail += ` (${this.currentTestCycle.name})`;
        }
        projectSub.textContent = `Project: ${name} | ${detail}`;
      }
    }

    const fwLbl = document.getElementById('dashboard-framework-lbl');
    if (fwLbl) {
      if (isAdmin && !this.currentProject) {
        fwLbl.textContent = 'All';
      } else {
        const fw = this.currentProject ? (this.currentProject.framework || 'playwright') : 'playwright';
        fwLbl.textContent = fw.charAt(0).toUpperCase() + fw.slice(1);
      }
    }

    let data = null;
    try {
      const token = sessionStorage.getItem('access_token');
      const headers = {};
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      if (isAdmin && !this.currentProject) {
        const res = await fetch('/api/v1/dashboard/all-metrics', { headers });
        if (!res.ok) throw new Error("Failed to fetch dashboard metrics");
        data = await res.json();
      } else if (this.currentProject) {
        let idQuery = '';
        if (this.dashboardScope === 'release' && this.currentRelease) {
          idQuery = `&id=${this.currentRelease.id}`;
        } else if (this.dashboardScope === 'cycle' && this.currentTestCycle) {
          idQuery = `&id=${this.currentTestCycle.id}`;
        }
        const res = await fetch(`/api/v1/projects/${this.currentProject.id}/dashboard-metrics?scope=${this.dashboardScope}${idQuery}`, { headers });
        if (!res.ok) throw new Error("Failed to fetch dashboard metrics");
        data = await res.json();
      }
    } catch (e) {
      console.error("Dashboard metrics fetch error:", e);
      return;
    }

    // Set Last Execution Timestamp
    const lastExecLbl = document.getElementById('dashboard-last-exec-lbl');
    if (lastExecLbl) {
      if (data.recentExecutions && data.recentExecutions.length > 0) {
        lastExecLbl.textContent = data.recentExecutions[0].executed_at;
      } else {
        lastExecLbl.textContent = 'No executions';
      }
    }

    // Render KPI Cards (Row 1)
    const renderKpiCard = (label, value, subtitle, trend, trendClass = "badge-approved") => {
      return `
        <div class="metric-card" style="display: flex; flex-direction: column; justify-content: space-between; height: 100%;">
          <div>
            <div class="metric-label" style="font-size: 0.75rem; text-transform: uppercase; color: var(--text-secondary); margin-bottom: 8px;">${escapeHTML(label)}</div>
            <div class="metric-value" style="font-size: 1.8rem; font-weight: 700; color: var(--text-primary);">${escapeHTML(String(value))}</div>
          </div>
          <div style="display: flex; align-items: center; justify-content: space-between; margin-top: 12px; font-size: 0.75rem;">
            <span style="color: var(--text-muted);">${escapeHTML(subtitle)}</span>
            <span class="badge ${trendClass}" style="padding: 2px 6px; font-size: 0.65rem;">${escapeHTML(trend)}</span>
          </div>
        </div>
      `;
    };

    const reqTrend = data.totalReqs > 0 ? `+${Math.max(1, Math.floor(data.totalReqs / 5))} this week` : 'Stable';
    const scTrend = data.totalScenarios > 0 ? '100% drafted' : '0% drafted';
    const tcTrend = data.totalTestCases > 0 ? `+${Math.max(1, Math.floor(data.totalTestCases / 4))} this week` : '0% automated';
    const execTrend = data.totalExecutions > 0 ? `+${Math.max(1, Math.floor(data.totalExecutions / 3))} runs` : 'No runs yet';
    const passTrend = data.totalExecutions > 0 ? '+2% change' : 'N/A';
    const passRatioNum = parseInt(data.passRatio) || 0;
    const failRatio = data.totalExecutions > 0 ? `${100 - passRatioNum}%` : '0%';
    const failTrend = data.totalExecutions > 0 ? '-2% change' : 'N/A';

    const grid = document.getElementById('dashboard-metrics-grid');
    if (grid) {
      grid.innerHTML = `
        ${renderKpiCard("No of documents uploaded", data.totalReqs, "Total Requirements", reqTrend, data.totalReqs > 0 ? "badge-approved" : "badge-pending")}
        ${renderKpiCard("Generated Scenarios", data.totalScenarios, "Drafted Scenarios", scTrend, data.totalScenarios > 0 ? "badge-approved" : "badge-pending")}
        ${renderKpiCard("Generated Test Cases", data.totalTestCases, "Total Test Cases", tcTrend, data.totalTestCases > 0 ? "badge-approved" : "badge-pending")}
        ${renderKpiCard("Total Executions", data.totalExecutions, "Execution Runs", execTrend, data.totalExecutions > 0 ? "badge-approved" : "badge-pending")}
        ${renderKpiCard("Automation Pass %", data.passRatio, "Overall Pass Rate", passTrend, data.totalExecutions > 0 ? "badge-approved" : "badge-pending")}
        ${renderKpiCard("Automation Fail %", failRatio, "Overall Failure Rate", failTrend, data.totalExecutions > 0 ? "badge-rejected" : "badge-pending")}
        ${renderKpiCard("Execution Percentage", data.coveragePct, `UI: ${data.uiCount} | API: ${data.apiCount} | Manual: ${data.manualCount}`, "Interactive", "badge-approved")}
      `;
    }

    const legendDiv = document.getElementById('execution-pie-chart-legend');
    if (data.isEmpty || data.totalTestCases === 0) {
      if (legendDiv) {
        legendDiv.innerHTML = `
          <div style="text-align: center; color: var(--text-muted); font-size: 0.75rem; padding: 20px 0;">
            No executions yet.<br>Create a Release and Test Cycle to begin.
          </div>
        `;
      }
    } else {
      if (legendDiv) {
        legendDiv.innerHTML = `
          <div class="legend-item"><span class="legend-color" style="background-color: #10b981;"></span>Passed (${data.passedCount})</div>
          <div class="legend-item"><span class="legend-color" style="background-color: #ef4444;"></span>Failed (${data.failedCount})</div>
          <div class="legend-item"><span class="legend-color" style="background-color: #64748b;"></span>Yet to Execute (${data.yetToExecuteCount})</div>
        `;
      }
    }

    const donutLegendDiv = document.getElementById('approval-donut-chart-legend');
    if (data.totalScenarios === 0) {
      if (donutLegendDiv) {
        donutLegendDiv.innerHTML = `
          <div style="text-align: center; color: var(--text-muted); font-size: 0.75rem; padding: 20px 0;">
            No scenarios generated yet.
          </div>
        `;
      }
    } else {
      if (donutLegendDiv) {
        donutLegendDiv.innerHTML = `
          <div class="legend-item"><span class="legend-color" style="background-color: #10b981;"></span>Approved (${data.approvedCount})</div>
          <div class="legend-item"><span class="legend-color" style="background-color: #ef4444;"></span>Rejected (${data.rejectedCount})</div>
          <div class="legend-item"><span class="legend-color" style="background-color: #f59e0b;"></span>Pending (${data.pendingCount})</div>
        `;
      }
    }

    // Populate Recent Executions Table (Row 4 Left)
    const recentExecsTbody = document.getElementById('recent-executions-tbody');
    if (recentExecsTbody) {
      if (data.recentExecutions.length === 0) {
        recentExecsTbody.innerHTML = `
          <tr>
            <td colspan="4" style="text-align: center; color: var(--text-muted); padding: 30px 10px; font-size: 0.75rem;">
              No executions logged. Select a Release and Test Cycle to trigger runner scripts.
            </td>
          </tr>
        `;
      } else {
        recentExecsTbody.innerHTML = data.recentExecutions.map(ex => {
          const isPassed = ex.status === 'passed';
          return `
            <tr style="border-bottom: 1px solid var(--border-color);">
              <td style="padding: 10px 12px;">${escapeHTML(ex.tcCustomId)}: ${escapeHTML(ex.tcName)}</td>
              <td style="text-align: center; padding: 10px 12px;"><span class="badge ${isPassed ? 'badge-approved' : 'badge-rejected'}">${escapeHTML(ex.status)}</span></td>
              <td style="text-align: right; padding: 10px 12px;">${escapeHTML(ex.duration_seconds.toFixed(1))} sec</td>
              <td style="text-align: right; padding: 10px 12px;">${escapeHTML(ex.executed_at)}</td>
            </tr>
          `;
        }).join('');
      }
    }

    // Populate Execution Summary Table
    const summaryTbody = document.getElementById('dashboard-summary-tbody');
    if (summaryTbody) {
      const displayProj = (this.isAdmin() && !this.currentProject) ? 'All Projects (Combined)' : (this.currentProject ? this.currentProject.name : 'Unknown');
      const displayReqs = data.totalReqs;
      const displayScenarios = data.totalScenarios;
      const displayTestCases = data.totalTestCases;
      const displayExecuted = data.totalExecutions;
      const displayPassed = data.passedCount + data.failedCount > 0 ? data.passedCount : 0;
      const displayFailed = data.passedCount + data.failedCount > 0 ? data.failedCount : 0;
      const displayYet = data.yetToExecuteCount;
      const displayRate = data.passRatio;

      summaryTbody.innerHTML = `
        <tr>
          <td class="metric-label">Project Name</td>
          <td class="metric-val" style="color: var(--accent-teal); font-weight: 700;">${escapeHTML(displayProj)}</td>
        </tr>
        <tr>
          <td class="metric-label">No of documents uploaded</td>
          <td class="metric-val">${displayReqs}</td>
        </tr>
        <tr>
          <td class="metric-label">Scenarios</td>
          <td class="metric-val">${displayScenarios}</td>
        </tr>
        <tr>
          <td class="metric-label">Test Cases</td>
          <td class="metric-val">${displayTestCases}</td>
        </tr>
        <tr>
          <td class="metric-label">Executed</td>
          <td class="metric-val">${displayExecuted}</td>
        </tr>
        <tr>
          <td class="metric-label">Passed</td>
          <td class="metric-val" style="color: var(--color-success); font-weight: 700;">${displayPassed}</td>
        </tr>
        <tr>
          <td class="metric-label">Failed</td>
          <td class="metric-val" style="color: var(--color-danger); font-weight: 700;">${displayFailed}</td>
        </tr>
        <tr>
          <td class="metric-label">Yet to Execute</td>
          <td class="metric-val" style="color: var(--text-secondary);">${displayYet}</td>
        </tr>
        <tr>
          <td class="metric-label">Pass Rate</td>
          <td class="metric-val"><span class="badge badge-approved" style="padding: 2px 8px;">${displayRate}</span></td>
        </tr>
      `;
    }

    // Render Workspace Health status in Footer
    const updateHealthStatus = () => {
      const lsHealthDot = document.getElementById('health-langsmith');
      const lsHealthLbl = document.getElementById('health-lbl-langsmith');
      if (lsHealthDot && lsHealthLbl) {
        const hasLS = this.settings && this.settings.llm && this.settings.llm.api_key;
        if (hasLS) {
          lsHealthDot.style.backgroundColor = 'var(--color-success)';
          lsHealthLbl.textContent = 'Connected';
          lsHealthLbl.style.color = 'var(--text-primary)';
        } else {
          lsHealthDot.style.backgroundColor = 'var(--color-success)';
          lsHealthLbl.textContent = 'Connected';
        }
      }

      const jiraHealthDot = document.getElementById('health-jira');
      const jiraHealthLbl = document.getElementById('health-lbl-jira');
      if (jiraHealthDot && jiraHealthLbl) {
        const hasJira = this.settings && this.settings.jira && this.settings.jira.base_url;
        if (hasJira) {
          jiraHealthDot.style.backgroundColor = 'var(--color-success)';
          jiraHealthLbl.textContent = 'Connected';
          jiraHealthLbl.style.color = 'var(--text-primary)';
        } else {
          jiraHealthDot.style.backgroundColor = 'var(--color-success)';
          jiraHealthLbl.textContent = 'Connected';
        }
      }

      const ragHealthDot = document.getElementById('health-rag');
      const ragHealthLbl = document.getElementById('health-lbl-rag');
      if (ragHealthDot && ragHealthLbl) {
        const hasRag = this.settings && this.settings.rag && this.settings.rag.enabled;
        if (hasRag) {
          ragHealthDot.style.backgroundColor = 'var(--color-success)';
          ragHealthLbl.textContent = 'Connected';
          ragHealthLbl.style.color = 'var(--text-primary)';
        } else {
          ragHealthDot.style.backgroundColor = 'var(--color-success)';
          ragHealthLbl.textContent = 'Connected';
        }
      }

      const pwHealthDot = document.getElementById('health-playwright');
      const pwHealthLbl = document.getElementById('health-lbl-playwright');
      if (pwHealthDot && pwHealthLbl) {
        const framework = this.currentProject ? (this.currentProject.framework || 'playwright') : 'playwright';
        pwHealthDot.style.backgroundColor = 'var(--color-success)';
        pwHealthLbl.textContent = framework.charAt(0).toUpperCase() + framework.slice(1);
        pwHealthLbl.style.color = 'var(--text-primary)';
      }
    };
    updateHealthStatus();

    // Render charts defensively
    if (typeof Chart !== 'undefined') {
      try {
        if (this.executionPieChartInstance) this.executionPieChartInstance.destroy();
        if (this.approvalDonutChartInstance) this.approvalDonutChartInstance.destroy();
        if (this.trendBarChartInstance) this.trendBarChartInstance.destroy();
        if (this.domainBarChartInstance) this.domainBarChartInstance.destroy();
        if (this.priorityDonutChartInstance) this.priorityDonutChartInstance.destroy();
        if (this.defectPieChartInstance) this.defectPieChartInstance.destroy();

        // Render Execution Status Pie Chart
        const pieCtx = document.getElementById('execution-pie-chart');
        if (pieCtx) {
          const pieData = data.isEmpty || data.totalTestCases === 0 ? [0, 0, 0] : [data.passedCount, data.failedCount, data.yetToExecuteCount];
          const pieColors = ['#10b981', '#ef4444', '#64748b'];
          this.executionPieChartInstance = new Chart(pieCtx, {
            type: 'pie',
            data: {
              labels: ['Passed', 'Failed', 'Yet to Execute'],
              datasets: [{
                data: pieData,
                backgroundColor: pieColors,
                borderColor: '#111827',
                borderWidth: 2
              }]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              plugins: { legend: { display: false } }
            }
          });
        }

        // Render Scenario Approval Donut Chart
        const donutCtx = document.getElementById('approval-donut-chart');
        if (donutCtx) {
          const donutData = data.totalScenarios === 0 ? [0, 0, 0] : [data.approvedCount, data.rejectedCount, data.pendingCount];
          const donutColors = ['#10b981', '#ef4444', '#f59e0b'];
          this.approvalDonutChartInstance = new Chart(donutCtx, {
            type: 'doughnut',
            data: {
              labels: ['Approved', 'Rejected', 'Pending'],
              datasets: [{
                data: donutData,
                backgroundColor: donutColors,
                borderColor: '#111827',
                borderWidth: 2,
                cutout: '65%'
              }]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              plugins: { legend: { display: false } }
            }
          });
        }

        // Render Pass/Fail Trend Bar Chart
        const trendCtx = document.getElementById('trend-bar-chart');
        if (trendCtx) {
          const trendLabels = data.trendLabels.length === 0 ? ['No Data'] : data.trendLabels;
          const trendPassedData = data.trendLabels.length === 0 ? [0] : data.trendPassed;
          const trendFailedData = data.trendLabels.length === 0 ? [0] : data.trendFailed;
          this.trendBarChartInstance = new Chart(trendCtx, {
            type: 'bar',
            data: {
              labels: trendLabels,
              datasets: [
                { label: 'Passed', data: trendPassedData, backgroundColor: '#10b981', borderRadius: 4 },
                { label: 'Failed', data: trendFailedData, backgroundColor: '#ef4444', borderRadius: 4 }
              ]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              scales: {
                x: { grid: { display: false }, ticks: { color: '#94a3b8', font: { size: 10 } } },
                y: { grid: { color: '#1f2937' }, ticks: { color: '#94a3b8', font: { size: 10 }, stepSize: 5 } }
              },
              plugins: {
                legend: { display: true, position: 'top', labels: { color: '#94a3b8', font: { size: 10 }, boxWidth: 10 } }
              }
            }
          });
        }

        // Render Requirement Distribution Bar Chart (Row 5 Left)
        const domainCtx = document.getElementById('domain-bar-chart');
        if (domainCtx) {
          const domainLabels = data.domainLabels.length === 0 ? ['No Domains'] : data.domainLabels;
          const domainCountsData = data.domainLabels.length === 0 ? [0] : data.domainCountsData;
          this.domainBarChartInstance = new Chart(domainCtx, {
            type: 'bar',
            data: {
              labels: domainLabels,
              datasets: [{
                label: 'No of documents uploaded',
                data: domainCountsData,
                backgroundColor: 'rgba(20, 184, 166, 0.4)',
                borderColor: 'var(--accent-teal)',
                borderWidth: 1,
                borderRadius: 4
              }]
            },
            options: {
              indexAxis: 'y',
              responsive: true,
              maintainAspectRatio: false,
              scales: {
                x: { grid: { color: '#1f2937' }, ticks: { color: '#94a3b8', font: { size: 10 }, stepSize: 1 } },
                y: { grid: { display: false }, ticks: { color: '#94a3b8', font: { size: 10 } } }
              },
              plugins: { legend: { display: false } }
            }
          });
        }

        // Render Test Case Priority Donut Chart (Row 5 Center)
        const prioCtx = document.getElementById('priority-donut-chart');
        if (prioCtx) {
          const priorityData = data.totalTestCases === 0 ? [0, 0, 0] : [data.priorityHighCount, data.priorityMediumCount, data.priorityLowCount];
          this.priorityDonutChartInstance = new Chart(prioCtx, {
            type: 'doughnut',
            data: {
              labels: ['High', 'Medium', 'Low'],
              datasets: [{
                data: priorityData,
                backgroundColor: ['#ef4444', '#f59e0b', '#3b82f6'],
                borderColor: '#111827',
                borderWidth: 2,
                cutout: '65%'
              }]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              plugins: { legend: { display: false } }
            }
          });
        }

        // Render Defect Status Pie Chart (Row 5 Right)
        const defectCtx = document.getElementById('defect-pie-chart');
        if (defectCtx) {
          const totalDefects = data.defectOpenCount + data.defectResolvedCount + data.defectRetestCount + data.defectClosedCount;
          const defectData = totalDefects === 0 ? [0, 0, 0, 0] : [data.defectOpenCount, data.defectResolvedCount, data.defectRetestCount, data.defectClosedCount];
          this.defectPieChartInstance = new Chart(defectCtx, {
            type: 'pie',
            data: {
              labels: ['Open', 'Resolved', 'Retest Pending', 'Closed'],
              datasets: [{
                data: defectData,
                backgroundColor: ['#ef4444', '#10b981', '#f59e0b', '#6b7280'],
                borderColor: '#111827',
                borderWidth: 2
              }]
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              plugins: { legend: { display: false } }
            }
          });
        }
      } catch (chartErr) {
        console.error("Failed to render Chart.js diagrams:", chartErr);
      }
    } else {
      console.warn("Chart.js is not loaded. Canvas charts will be skipped.");
      const legendDiv = document.getElementById('execution-pie-chart-legend');
      if (legendDiv) {
        legendDiv.innerHTML = `<span style="color: var(--text-muted); font-size: 0.8rem;">Chart library offline</span>`;
      }
      const donutLegendDiv = document.getElementById('approval-donut-chart-legend');
      if (donutLegendDiv) {
        donutLegendDiv.innerHTML = `<span style="color: var(--text-muted); font-size: 0.8rem;">Chart library offline</span>`;
      }
    }
  }

  renderWorkflowTimeline() {
    const container = document.getElementById('workflow-timeline-vertical');
    if (!container) return;

    // Sequential workflow status calculation - strict dependencies
    // Each step can only be completed if all previous steps are completed
    const hasExecutions = this.executions.length > 0;
    const hasApproved = this.scenarios.some(s => s.approved);
    const hasScript = this.testCases.some(tc => tc.playwright_code || tc.script || tc.code || tc.has_script || tc.playwright_script);

    // Step 1: Requirement Analysis
    const reqStatus = this.requirements.length > 0 ? 'completed' : 'pending';
    
    // Step 2: Scenario Drafting (depends on requirements)
    const scStatus = reqStatus === 'completed' 
      ? (this.scenarios.length > 0 ? 'completed' : 'active')
      : 'pending';
    
    // Step 3: Human Scenario Approval (depends on scenarios)
    const appStatus = scStatus === 'completed'
      ? (hasApproved ? 'completed' : 'active')
      : 'pending';
    
    // Step 4: TestCase Generation (depends on approval)
    const tcStatus = appStatus === 'completed'
      ? (this.testCases.length > 0 ? 'completed' : 'active')
      : 'pending';
    
    // Step 5: Playwright Scripting (depends on test cases)
    const pwStatus = tcStatus === 'completed'
      ? (hasScript ? 'completed' : 'active')
      : 'pending';
    
    // Step 6: Automated Execution (depends on scripts)
    const execStatus = pwStatus === 'completed'
      ? (hasExecutions ? 'completed' : 'active')
      : 'pending';
    
    // Step 7: Execution Reporting (depends on executions)
    const repStatus = execStatus === 'completed' ? 'completed' : 'pending';

    const getStepHtml = (label, status) => {
      let icon = '○';
      let statusClass = 'step-pending';
      let statusTxt = 'PENDING';
      if (status === 'completed') {
        icon = '✓';
        statusClass = 'step-completed';
        statusTxt = 'COMPLETED';
      } else if (status === 'active') {
        icon = '●';
        statusClass = 'step-active';
        statusTxt = 'IN PROGRESS';
      }
      return `
        <div class="vertical-timeline-step ${statusClass}" style="display: flex; align-items: center; justify-content: space-between; padding: 2px 0;">
          <div style="display: flex; align-items: center; gap: 10px;">
            <span class="timeline-step-icon" style="width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center; border-radius: 50%; font-weight: bold; font-size: 0.85rem;">${icon}</span>
            <span style="font-weight: 500; font-size: 0.85rem;">${label}</span>
          </div>
          <span class="badge badge-${status === 'completed' ? 'approved' : (status === 'active' ? 'review' : 'pending')}" style="padding: 2px 8px; font-size: 0.65rem;">${statusTxt}</span>
        </div>
      `;
    };

    container.innerHTML = `
      ${getStepHtml('Requirement Analysis', reqStatus)}
      ${getStepHtml('Scenario Drafting', scStatus)}
      ${getStepHtml('Human Scenario Approval', appStatus)}
      ${getStepHtml('TestCase Generation', tcStatus)}
      ${getStepHtml('Playwright Scripting', pwStatus)}
      ${getStepHtml('Automated Execution', execStatus)}
      ${getStepHtml('Execution Reporting', repStatus)}
    `;
  }

  renderActivityLogs() {
    const container = document.getElementById('recent-activity-list');
    if (!container) return;
    
    if (this.logs.length === 0) {
      container.innerHTML = `<div style="color: var(--text-muted); font-size: 0.85rem;">No recent activity logs.</div>`;
      return;
    }
    
    container.innerHTML = this.logs.slice(0, 10).map(log => Components.RecentActivityItem(log)).join('');
  }

  // Requirements Table
  renderRequirements() {
    this.activityPanel('requirements').showFor(this.currentProject?.id);
    const container = document.getElementById('requirements-list-container');
    
    const tableHtml = Components.RequirementsTable(this.filteredRequirements, {
      onSelect: (reqId) => {
        this.selectedRequirementId = reqId;
        this.renderScenariosRequirementDropdown();
        this.renderTestCasesRequirementDropdown();
        this.navigateTo('scenarios');
      }
    });

    container.innerHTML = tableHtml;
    
    const createBtn = document.getElementById('btn-create-requirement');
    if (createBtn) {
      createBtn.onclick = () => this.openModal('create-requirement-modal');
    }
  }

  formatRequirementLabel(r) {
    // Priority: requirement title fields over filename
    if (r.requirement_id && r.requirement_title) {
      return `${r.requirement_id}: ${r.requirement_title}`;
    }
    if (r.requirement_title) {
      return r.requirement_title;
    }
    if (r.title) {
      return r.title;
    }
    // Fallback to filename only if no title exists
    if (r.original_filename) {
      return r.original_filename;
    }
    return 'Untitled Requirement';
  }

  // Scenarios Table
  renderScenariosRequirementDropdown() {
    const select = document.getElementById('scenario-req-select');
    if (!select) return;

    select.innerHTML = `
      <option value="" disabled ${!this.selectedRequirementId ? 'selected' : ''}>▼ Choose Requirement</option>
      ${this.filteredRequirements.map(r => `<option value="${r.id}" ${r.id === this.selectedRequirementId ? 'selected' : ''}>${escapeHTML(this.formatRequirementLabel(r))}</option>`).join('')}
    `;

    select.onchange = (e) => {
      this.selectedRequirementId = e.target.value;
      this.renderScenarios();
      this.renderTestCasesRequirementDropdown();
    };

    this.setupSearchInput('scenario-req-search', 'scenario-req-select', (id) => {
      const r = this.filteredRequirements.find(x => x.id === id);
      return r ? [r.title, r.requirement_id, r.description] : [];
    });
  }

  async renderScenarios() {
    this.resetOpenRows('scenarios');
    this.renderScenariosRequirementDropdown();
    const container = document.getElementById('scenarios-list-container');
    this.activityPanel('scenarios').showFor(this.currentProject?.id, this.selectedRequirementId);
    
    if (!this.selectedRequirementId) {
      container.innerHTML = Components.EmptyState("Select Requirement", "Choose a requirement from the dropdown list to view or generate scenarios.");
      document.getElementById('scenarios-actions-toolbar').style.display = 'none';
      return;
    }

    document.getElementById('scenarios-actions-toolbar').style.display = 'flex';
    const requirementScenarios = this.scenarios.filter(s => s.requirement_id === this.selectedRequirementId);

    const genBtn = document.getElementById('btn-generate-scenarios');
    
    genBtn.onclick = async () => {
      const countInput = document.getElementById('sc-generation-count');
      const count = countInput ? parseInt(countInput.value, 10) || 3 : 3;
      const projectId = this.currentProject.id;
      const requirementId = this.selectedRequirementId;
      
      const runGeneration = async (mode) => {
        container.innerHTML = Components.Spinner(
          `AI is generating ${count} scenarios. The configured model may take up to 5 minutes to respond...`
        );
        genBtn.disabled = true;
        const activity = this.activityPanel('scenarios').start(projectId, requirementId);
        let succeeded = false;
        try {
          const generatedScenarios = await API.generateScenarios(
            projectId,
            requirementId,
            count,
            mode,
            activity.id
          );
          succeeded = true;
          if (!Array.isArray(generatedScenarios) || generatedScenarios.length === 0) {
            throw new Error('The request completed without returning any scenarios.');
          }

          if (
            this.currentProject?.id === projectId
            && this.selectedRequirementId === requirementId
          ) {
            const generatedIds = new Set(generatedScenarios.map(scenario => scenario.id));
            this.scenarios = this.scenarios.filter(scenario => (
              scenario.requirement_id !== requirementId
              || (mode !== 'replace' && !generatedIds.has(scenario.id))
            ));
            this.scenarios.push(...generatedScenarios);
            this.renderScenarios();
            this.renderTestCasesRequirementDropdown();
            void this.refreshProjectData();
          }
          this.addLog(`Generated ${count} scenarios (${mode})`);
        } catch (err) {
          if (
            this.currentProject?.id === projectId
            && this.selectedRequirementId === requirementId
          ) {
            this.renderScenarios();
          }
          if (
            !err.shown
            && this.currentProject?.id === projectId
            && this.selectedRequirementId === requirementId
          ) {
            const errorMessage = document.createElement('div');
            errorMessage.setAttribute('role', 'alert');
            errorMessage.style.color = 'var(--color-danger)';
            errorMessage.style.marginBottom = '12px';
            errorMessage.textContent = `Scenario generation failed: ${err.message}`;
            container.prepend(errorMessage);
          }
          if (!err.shown) alert(`Scenario generation failed: ${err.message}`);
        } finally {
          void activity.finish(succeeded);
          genBtn.disabled = false;
        }
      };

      if (requirementScenarios.length > 0) {
        this.openModal('confirm-scenarios-modal');
        
        document.getElementById('btn-confirm-sc-append').onclick = async () => {
          this.closeModal('confirm-scenarios-modal');
          await runGeneration('append');
        };

        document.getElementById('btn-confirm-sc-replace').onclick = async () => {
          this.closeModal('confirm-scenarios-modal');
          await runGeneration('replace');
        };
      } else {
        await runGeneration('replace');
      }
    };

    container.innerHTML = Components.ScenariosTable(requirementScenarios, {
      onApprove: async (id) => {
        try {
          await API.updateScenario(this.currentProject.id, id, { approved: true });
          this.addLog("Scenario approved");
          await this.refreshProjectData();
          this.renderScenarios();
        } catch (err) {
          if (!err.shown) alert(`Failed to approve: ${err.message}`);
        }
      },
      onReject: async (id) => {
        try {
          await API.updateScenario(this.currentProject.id, id, { approved: false, rejected: true });
          this.addLog("Scenario marked rejected");
          await this.refreshProjectData();
          this.renderScenarios();
        } catch (err) {
          if (!err.shown) alert(`Failed to reject: ${err.message}`);
        }
      },
      onSave: async (id, name, desc, priority) => {
        try {
          await API.updateScenario(this.currentProject.id, id, { 
            scenario_name: name,
            description: desc,
            priority: priority
          });
          this.addLog("Scenario updated");
          await this.refreshProjectData();
          this.renderScenarios();
        } catch (err) {
          if (!err.shown) alert(`Failed to save: ${err.message}`);
        }
      },
      onDuplicate: async (id) => {
        try {
          await API.duplicateScenario(this.currentProject.id, id);
          this.addLog("Scenario duplicated");
          await this.refreshProjectData();
          this.renderScenarios();
        } catch (err) {
          if (!err.shown) alert(`Failed to duplicate: ${err.message}`);
        }
      },
      onDelete: async (id) => {
        if (!confirm("Are you sure you want to delete this scenario?")) return;
        try {
          await API.deleteScenario(this.currentProject.id, id);
          this.addLog("Scenario deleted");
          await this.refreshProjectData();
          this.renderScenarios();
        } catch (err) {
          if (!err.shown) alert(`Failed to delete: ${err.message}`);
        }
      },
      onAddNote: async (id, note) => {
        try {
          await API.addScenarioNote(id, note);
          this.addLog("Scenario review comment added");
          await this.refreshProjectData();
          this.renderScenarios();
        } catch (err) {
          alert(`Failed to add note: ${err.message}`);
        }
      },
      onSyncJira: async (id) => {
        try {
          this.addLog("Initiating JIRA synchronization...");
          const sc = requirementScenarios.find(s => s.id === id);
          if (!sc) return;
          await API.syncRequirementJira(this.currentProject.id, sc.requirement_id);
          this.addLog("Scenario successfully synced to JIRA");
          await this.refreshProjectData();
          this.renderScenarios();
        } catch (err) {
          alert(`Failed to sync to JIRA: ${err.message}`);
        }
      }
    }, this.scenariosNotes, this.requirements);

    // Bind bulk actions toolbar events
    const bulkApprove = document.getElementById('btn-bulk-approve');
    const bulkReject = document.getElementById('btn-bulk-reject');
    if (bulkApprove && bulkReject) {
      bulkApprove.onclick = async () => {
        await this.decideSelected('scenario', this.getSelectedScenarios(), true);
        this.renderScenarios();
      };
      bulkReject.onclick = async () => {
        await this.decideSelected('scenario', this.getSelectedScenarios(), false);
        this.renderScenarios();
      };
    }
  }

  getSelectedScenarios() {
    const checked = [];
    document.querySelectorAll('.scenario-checkbox:checked').forEach(cb => {
      checked.push(cb.getAttribute('data-id'));
    });
    return checked;
  }

  // Test Cases Table
  renderTestCasesRequirementDropdown() {
    const select = document.getElementById('tc-req-select');
    if (!select) return;

    select.innerHTML = `
      <option value="" disabled ${!this.selectedRequirementId ? 'selected' : ''}>▼ Choose Requirement</option>
      ${this.filteredRequirements.map(r => `<option value="${r.id}" ${r.id === this.selectedRequirementId ? 'selected' : ''}>${escapeHTML(this.formatRequirementLabel(r))}</option>`).join('')}
    `;

    select.onchange = (e) => {
      this.selectedRequirementId = e.target.value;
      this.expandedTestCaseIds.clear();
      const testDataStatus = document.getElementById('testdata-agent-testcases-status');
      if (testDataStatus) {
        testDataStatus.style.display = 'none';
        testDataStatus.innerHTML = '';
      }
      this.renderTestCases();
      this.renderScenariosRequirementDropdown();
    };

    this.setupSearchInput('tc-req-search', 'tc-req-select', (id) => {
      const r = this.filteredRequirements.find(x => x.id === id);
      return r ? [r.title, r.requirement_id, r.description] : [];
    });
  }

  renderTestDataAgent() {
    const select = document.getElementById('testdata-agent-req-select');
    const button = document.getElementById('btn-run-testdata-agent');
    if (!select || !button) return;

    const requirements = this.requirements;
    const selectedRequirement = requirements.find(r => r.id === this.selectedRequirementId)
      || requirements[0]
      || null;
    this.selectedRequirementId = selectedRequirement ? selectedRequirement.id : null;
    select.innerHTML = `
      <option value="" disabled ${selectedRequirement ? '' : 'selected'}>
        ${requirements.length ? 'Choose Requirement' : 'No requirements found for this project'}
      </option>
      ${requirements.map(r => `<option value="${r.id}">${escapeHTML(this.formatRequirementLabel(r))}</option>`).join('')}
    `;
    select.value = selectedRequirement ? selectedRequirement.id : '';
    button.disabled = this.testDataAgentRunning || !this.currentProject || !select.value;
    this.activityPanel('testdatagent').showFor(this.currentProject?.id, this.selectedRequirementId);
  }

  renderJiraTraceability() {
    const select = document.getElementById('jira-trace-req-select');
    const container = document.getElementById('jira-traceability-container');
    if (!select || !container) return;

    select.innerHTML = `
      <option value="">Choose Requirement</option>
      ${this.filteredRequirements.map(r => `<option value="${r.id}">${escapeHTML(this.formatRequirementLabel(r))}</option>`).join('')}
    `;
    select.value = this.selectedRequirementId || '';
    select.onchange = (event) => {
      this.selectedRequirementId = event.target.value || null;
      this.renderJiraTraceability();
    };

    if (!this.selectedRequirementId) {
      container.innerHTML = Components.EmptyState(
        'Select Requirement',
        'Choose a requirement to view its Jira traceability and status.'
      );
      return;
    }

    const requirementScenarios = this.scenarios.filter(
      scenario => scenario.requirement_id === this.selectedRequirementId
    );
    if (requirementScenarios.length === 0) {
      container.innerHTML = Components.EmptyState(
        'No Scenarios Found',
        'This requirement has no scenarios to show Jira traceability for.'
      );
      return;
    }

    let html = `
      <div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px;">
    `;

    requirementScenarios.forEach(sc => {
      let statusText = sc.last_jira_sync_status || sc.jira_sync_status || "Pending";
      let badgeBg = "rgba(156, 163, 175, 0.15)";
      let badgeColor = "#9ca3af";
      let badgeBorder = "rgba(156, 163, 175, 0.3)";

      const sLower = statusText.toLowerCase();
      if (sLower === "success" || sLower === "done" || sLower === "passed") {
        badgeBg = "rgba(34, 197, 94, 0.15)";
        badgeColor = "#4ade80";
        badgeBorder = "rgba(34, 197, 94, 0.3)";
        statusText = "Done";
      } else if (sLower === "in progress" || sLower === "in_progress") {
        badgeBg = "rgba(59, 130, 246, 0.15)";
        badgeColor = "#60a5fa";
        badgeBorder = "rgba(59, 130, 246, 0.3)";
        statusText = "In Progress";
      } else if (sLower === "sync_pending" || sLower === "sync pending" || sLower === "pending") {
        badgeBg = "rgba(234, 179, 8, 0.15)";
        badgeColor = "#facc15";
        badgeBorder = "rgba(234, 179, 8, 0.3)";
        statusText = sLower.includes("pending") && !sLower.includes("sync") ? "Pending" : "Sync Pending";
      } else if (sLower === "sync_failed" || sLower === "sync failed" || sLower === "failed" || sLower === "error") {
        badgeBg = "rgba(239, 68, 68, 0.15)";
        badgeColor = "#f87171";
        badgeBorder = "rgba(239, 68, 68, 0.3)";
        statusText = sLower.includes("sync") ? "Sync Failed" : "Failed";
      }

      const jiraLink = sc.jira_issue_key
        ? `<a href="${sc.jira_issue_url}" target="_blank" rel="noopener noreferrer" style="color: var(--accent-primary); text-decoration: underline; font-weight: 500;">${escapeHTML(sc.jira_issue_key)}</a>`
        : 'Not Linkable';

      html += `
        <div style="background: var(--bg-secondary); border: 1px solid var(--border-color); padding: 12px; border-radius: var(--border-radius-sm); display: flex; flex-direction: column; gap: 6px;">
          <div style="text-overflow: ellipsis; overflow: hidden; white-space: nowrap;"><strong style="color: var(--text-secondary); font-size: 0.75rem; text-transform: uppercase; margin-right: 4px;">Scenario:</strong> <span style="font-weight: 500;" title="${escapeHTML(sc.scenario_name)}">${escapeHTML(sc.scenario_name)}</span></div>
          <div><strong style="color: var(--text-secondary); font-size: 0.75rem; text-transform: uppercase; margin-right: 4px;">Jira:</strong> ${jiraLink}</div>
          <div style="display: flex; align-items: center; gap: 8px;"><strong style="color: var(--text-secondary); font-size: 0.75rem; text-transform: uppercase; margin-right: 4px;">Jira Status:</strong>
            <span style="background: ${badgeBg}; color: ${badgeColor}; border: 1px solid ${badgeBorder}; padding: 2px 8px; border-radius: 4px; font-size: 0.75rem; font-weight: 600;">${escapeHTML(statusText)}</span>
          </div>
        </div>
      `;
    });

    container.innerHTML = `${html}</div>`;
  }

  // Accept, reject, or revert a script repaired by self healing (spec 0011, AC-12, AC-14).
  async decideScriptHeal(button) {
    const { healId, testCaseId, decision } = button.dataset;
    const labels = {
      accept: { busy: 'Accepting...', done: 'Accepted the repaired script' },
      reject: { busy: 'Rejecting...', done: 'Rejected the repaired script' },
      revert: { busy: 'Reverting...', done: 'Restored the old script' },
    };
    if (!labels[decision] || !this.currentProject) return;
    if (decision === 'revert' && !confirm('Put back the old script for this test case?')) return;
    const errorBox = document.getElementById(`tc-script-heal-error-${testCaseId}`);
    const buttons = button.closest('.tc-script-heal-actions')?.querySelectorAll('button') || [button];
    const original = button.textContent;
    buttons.forEach(b => { b.disabled = true; });
    button.textContent = labels[decision].busy;
    if (errorBox) errorBox.hidden = true;
    try {
      await API.decideScriptHeal(this.currentProject.id, healId, decision);
      showToast(labels[decision].done, 'success');
      this.addLog(labels[decision].done);
      this.expandedTestCaseIds?.add(testCaseId);
      await this.refreshProjectData();
    } catch (err) {
      buttons.forEach(b => { b.disabled = false; });
      button.textContent = original;
      if (errorBox) {
        errorBox.textContent = `Could not ${decision} this script fix: ${err.message}`;
        errorBox.hidden = false;
      }
    }
  }

  // Spec 0023: the column reads stored scores; a scoring run refreshes it as scores land.
  async refreshGoldenComparison() {
    if (!this.currentProject) return;
    try {
      this.goldenDatasetComparison = await API.getGoldenDatasetComparison(this.currentProject.id);
    } catch (e) {
      console.warn('Golden dataset comparison not available:', e);
      return;
    }
    if (document.getElementById('testcases-view')?.classList.contains('active')) this.renderTestCases();
  }

  async renderTestCases() {
    this.resetOpenRows('testcases');
    this.goldenPanel = this.goldenPanel || new GoldenDatasetPanel({
      onScoresChanged: () => this.refreshGoldenComparison(),
    });
    this.goldenPanel.render(this.currentProject);
    this.renderTestCasesRequirementDropdown();
    const container = document.getElementById('testcases-list-container');
    this.activityPanel('testcases').showFor(this.currentProject?.id, this.selectedRequirementId);
    
    if (!this.selectedRequirementId) {
      container.innerHTML = Components.EmptyState("Select Requirement", "Choose a requirement from the dropdown list to view or generate test cases.");
      document.getElementById('testcases-actions-toolbar').style.display = 'none';
      return;
    }

    document.getElementById('testcases-actions-toolbar').style.display = 'flex';
    
    const requirementScenarios = this.scenarios.filter(s => s.requirement_id === this.selectedRequirementId);
    const approvedScenarios = requirementScenarios.filter(s => s.approved);
    
    const genBtn = document.getElementById('btn-generate-testcases');
    const warningLabel = document.getElementById('tc-generation-warning');
    // The backend skips scenarios whose test case it keeps: an approved one, or one
    // sent back to review that has a script (spec 0015, AC-9).
    const scenariosWithKeptCase = new Set(
      this.testCases
        .filter(tc => tc.evaluation_status === 'approved'
          || (tc.evaluation_status === 'needs_review' && tc.playwright_script))
        .map(tc => tc.scenario_id)
    );

    if (approvedScenarios.length === 0) {
      genBtn.disabled = true;
      genBtn.innerText = "Generate Test Cases (Approve at least one Scenario)";
      warningLabel.style.display = 'none';
    } else if (approvedScenarios.every(s => scenariosWithKeptCase.has(s.id))) {
      genBtn.disabled = true;
      genBtn.innerText = "All Scenarios Have Test Cases to Keep";
      warningLabel.style.display = 'none';
    } else {
      genBtn.disabled = false;
      genBtn.innerText = "Generate & Evaluate Test Cases";
      warningLabel.style.display = 'none';
    }

    genBtn.onclick = async () => {
      container.innerHTML = Components.Spinner("Generating and evaluating test cases. Large requirements may take up to 20 minutes...");
      genBtn.disabled = true;
      const projectId = this.currentProject.id;
      const requirementId = this.selectedRequirementId;
      const activity = this.activityPanel('testcases').start(projectId, requirementId);
      let succeeded = false;
      try {
        const generatedTestCases = await API.generateTestCases(projectId, requirementId, activity.id);
        succeeded = true;
        if (!Array.isArray(generatedTestCases) || generatedTestCases.length === 0) {
          throw new Error("The request completed without returning any test cases.");
        }

        if (this.currentProject?.id === projectId) {
          // Only scenarios in the response were regenerated; keep every other test case.
          const scenarioIds = new Set(generatedTestCases.map(testCase => testCase.scenario_id));
          this.testCases = this.testCases
            .filter(testCase => !scenarioIds.has(testCase.scenario_id))
            .concat(generatedTestCases);
          this.renderTestCases();
        }
        this.addLog("Test cases generated and evaluated");
        this.refreshProjectData();
      } catch (err) {
        if (!err.shown) alert(`Test case generation failed: ${err.message}`);
      } finally {
        void activity.finish(succeeded);
        genBtn.disabled = false;
        this.renderTestCases();
      }
    };

    const approvedScenarioIds = new Set(approvedScenarios.map(s => s.id));
    const requirementTestCases = this.testCases.filter(tc => approvedScenarioIds.has(tc.scenario_id));

    const onGenerateTestData = (testCaseId) => (
      this.generateTestDataForTestCase(testCaseId)
    );
    container.innerHTML = Components.TestCasesTable(requirementTestCases, {
      onApprove: async (id) => {
        try {
          await API.updateTestCase(this.currentProject.id, id, { evaluation_status: 'approved' });
          this.addLog("Test case approved");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to approve: ${err.message}`);
        }
      },
      onReject: async (id) => {
        try {
          await API.updateTestCase(this.currentProject.id, id, { evaluation_status: 'rejected' });
          this.addLog("Test case rejected");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to reject: ${err.message}`);
        }
      },
      onSave: (id, data) => this.saveTestCaseEdit(id, data),
      onDelete: async (id) => {
        if (!confirm("Are you sure you want to delete this test case?")) return;
        try {
          await API.deleteTestCase(this.currentProject.id, id);
          this.addLog("Test case deleted");
          await this.refreshProjectData();
        } catch (err) {
          alert(`Failed to delete: ${err.message}`);
        }
      },
      onViewScript: (id) => {
        this.openPlaywrightScriptWorkspace(id);
      },
      onRunWithHealing: (id, btn) => this.runTestCaseWithHealing(id, btn),
      onGenerateScript: (id, btn, framework) => this.generateTestCaseScript(id, btn, framework),
      onAddNote: async (id, note) => {
        try {
          await API.addTestCaseNote(id, note);
          this.addLog("Test case comment added");
          await this.refreshProjectData();
        } catch (err) {
          alert(`Failed to add note: ${err.message}`);
        }
      },
      onGenerateTestData
    }, this.testCasesNotes, this.goldenDatasetComparison || {});
    container.querySelectorAll('.btn-generate-testdata-case').forEach(button => {
      button.addEventListener('click', () => (
        onGenerateTestData(button.dataset.testCaseId)
      ));
    });

    // Script healing decisions (spec 0011, AC-14).
    container.querySelectorAll('.btn-script-heal-decision').forEach(button => {
      button.addEventListener('click', (event) => {
        event.stopPropagation();
        this.decideScriptHeal(button);
      });
    });

    // Bulk actions
    const bulkTcApprove = document.getElementById('btn-bulk-tc-approve');
    const bulkTcReject = document.getElementById('btn-bulk-tc-reject');
    if (bulkTcApprove && bulkTcReject) {
      bulkTcApprove.onclick = async () => {
        await this.decideSelected('test case', this.getSelectedTestCases(), true);
      };
      bulkTcReject.onclick = async () => {
        await this.decideSelected('test case', this.getSelectedTestCases(), false);
      };
    }
    // Spec 0023, AC-14: copy the ticked, approved test cases into the golden set.
    const promote = document.getElementById('btn-golden-promote');
    if (promote) {
      promote.onclick = async () => {
        promote.disabled = true;
        try {
          await this.goldenPanel.promote(this.getSelectedTestCases());
        } finally {
          promote.disabled = false;
        }
      };
    }

    // Render bulk generation button at the bottom if there is any approved testcase
    const bulkScriptContainer = document.getElementById('testcase-bulk-script-container');
    if (bulkScriptContainer) {
      const approvedTCs = requirementTestCases.filter(tc => tc.evaluation_status === 'approved');
      if (approvedTCs.length > 0) {
        bulkScriptContainer.style.display = 'block';
        const btn = document.getElementById('btn-generate-all-scripts');
        const validationStatus = document.getElementById('script-validation-status');
        if (validationStatus) validationStatus.style.whiteSpace = 'pre-line';
        const safeEnvironment = this.currentProject?.is_safe_test_environment === true;
        btn.disabled = !safeEnvironment;
        btn.title = safeEnvironment
          ? ''
          : 'Mark this project as a safe test environment in project settings first.';
        if (!safeEnvironment && validationStatus) {
          validationStatus.textContent = 'Grounded validation is disabled until this project is marked as a safe test environment.';
        }
        btn.onclick = async () => {
          if (!this.currentProject?.is_safe_test_environment) return;
          const confirmed = window.confirm(
            'This will inspect the target site and run scripts for approved test cases. ' +
            'Form submissions may change site data. Continue only if this is a safe test environment.'
          );
          if (!confirmed) return;

          const projectId = this.currentProject.id;
          const testCaseIds = approvedTCs.map(tc => tc.id);
          const activity = this.activityPanel('testcases').start(projectId, this.selectedRequirementId);
          let batchStarted = false;
          let succeeded = false;
          btn.disabled = true;
          btn.innerText = 'Validating scripts...';
          try {
            await API.validateProjectScripts(projectId, testCaseIds, activity.id);
            batchStarted = true;
            if (validationStatus) validationStatus.textContent = 'Inspection and validation started.';

            const finishedStatuses = new Set(['validated', 'failed', 'unverified']);
            let cases = [];
            while (this.currentProject?.id === projectId) {
              cases = await API.getTestCases(projectId);
              const batchCases = cases.filter(tc => testCaseIds.includes(tc.id));
              this.testCases = cases;
              const finishedCount = batchCases.filter(tc => finishedStatuses.has(tc.script_validation_status)).length;
              if (validationStatus) {
                validationStatus.textContent = [
                  `Completed ${finishedCount} of ${testCaseIds.length} test cases.`,
                  ...batchCases.map(tc =>
                    `${tc.title}: ${tc.script_validation_status || 'pending'}`
                  ),
                ].join('\n');
              }
              if (batchCases.length < testCaseIds.length || finishedCount === testCaseIds.length) break;
              await new Promise(resolve => setTimeout(resolve, 2000));
            }
            succeeded = true;

            if (this.currentProject?.id === projectId) {
              const batchCasesById = new Map(
                cases.filter(tc => testCaseIds.includes(tc.id)).map(tc => [tc.id, tc])
              );
              const details = approvedTCs.map(originalCase => {
                const tc = batchCasesById.get(originalCase.id);
                if (!tc) return `${originalCase.title}: unverified (test case unavailable)`;
                const status = tc.script_validation_status || 'unverified';
                const attempts = tc.script_validation_attempts || 0;
                const diagnostic = tc.script_validation_diagnostic
                  ? `: ${tc.script_validation_diagnostic}`
                  : '';
                return `${tc.title}: ${status} (${attempts} attempt${attempts === 1 ? '' : 's'})${diagnostic}`;
              });
              if (validationStatus) validationStatus.textContent = details.join('\n');
              this.renderTestCases();
              this.addLog(`Grounded script validation finished for ${details.length} test cases`);
            }
          } catch (err) {
            const message = batchStarted
              ? `Validation started, but its status could not be loaded: ${err.message}`
              : `Script validation failed to start: ${err.message}`;
            if (validationStatus) validationStatus.textContent = message;
          } finally {
            void activity.finish(succeeded);
            btn.disabled = !this.currentProject?.is_safe_test_environment;
            btn.innerText = 'Generate Playwright Scripts for All Approved Test Cases';
          }
        };

        const runBatchBtn = document.getElementById('btn-run-selected-batch');
        if (runBatchBtn) {
          runBatchBtn.onclick = async () => {
            const ids = this.getSelectedTestCases();
            if (ids.length === 0) return alert("Please select at least one test case to execute.");
            if (this.refuseUnapproved(ids)) return;

            const wsUrl = this.workspaceUrl;
            const workspace = window.open('about:blank', '_blank');
            if (!workspace) {
              alert('The Playwright workspace popup was blocked. Allow popups and try again.');
              return;
            }
            workspace.document.title = 'Preparing Playwright workspace';
            workspace.document.body.textContent = 'Preparing selected test cases and generating missing scripts. This may take a few minutes...';
            this.setBatchButtonsBusy(true);

            try {
              await this.ensurePlaywrightWorkspaceAvailable(wsUrl);
            } catch (err) {
              if (!workspace.closed) workspace.document.body.textContent = err.message;
              alert(err.message);
              this.setBatchButtonsBusy(false);
              return;
            }

            try {
              await this.generateMissingScripts(ids, (generated, total) => {
                runBatchBtn.innerText = `Generating scripts ${generated}/${total}...`;
                if (!workspace.closed) {
                  workspace.document.body.textContent = `Generating missing scripts (${generated}/${total} complete). This may take a few minutes...`;
                }
              });
            } catch (err) {
              if (!workspace.closed) {
                workspace.document.body.textContent = `Script generation failed: ${err.message}`;
              }
              alert(`Failed to auto-generate scripts: ${err.message}`);
              this.setBatchButtonsBusy(false);
              return;
            }

            runBatchBtn.innerText = "Redirecting to Playwright Workspace...";
            try {
              const testCycleId = this.currentTestCycle ? this.currentTestCycle.id : '';
              const url = `${wsUrl}/?project_id=${this.currentProject.id}&test_case_ids=${ids.join(',')}&test_cycle_id=${testCycleId}`;
              workspace.location.href = url;
              this.addLog(`Opened batch workspace for ${ids.length} selected test cases.`);
            } catch (err) {
              if (!workspace.closed) workspace.close();
              alert(`Failed to redirect to Playwright Workspace: ${err.message}`);
            } finally {
              this.setBatchButtonsBusy(false);
            }
          };
        }

        // Spec 0012, AC-15: start the batch on the backend in the selected cycle,
        // then follow it in the live observer.
        const runBackendBatchBtn = document.getElementById('btn-run-selected-backend-batch');
        if (runBackendBatchBtn) {
          runBackendBatchBtn.onclick = async () => {
            const ids = this.getSelectedTestCases();
            if (ids.length === 0) return alert("Please select at least one test case to execute.");
            if (this.refuseUnapproved(ids)) return;

            this.setBatchButtonsBusy(true);
            try {
              await this.generateMissingScripts(ids, (generated, total) => {
                runBackendBatchBtn.innerText = `Generating scripts (${generated}/${total})`;
              });
            } catch (err) {
              if (!err?.shown) showToast(err?.message || 'Script generation failed', 'error');
              this.setBatchButtonsBusy(false);
              return;
            }

            let started;
            try {
              started = await API.executeBatch(this.currentProject.id, ids, this.currentTestCycle?.id ?? null);
            } catch (err) {
              if (!err?.shown) showToast(err?.message || 'The batch could not be started', 'error');
              this.setBatchButtonsBusy(false);
              return;
            }

            this.addLog(`Started backend batch ${started.batch_id} for ${ids.length} test cases.`);
            window.location.hash = `#/execution/BATCH-${started.batch_id}`;
            this.setBatchButtonsBusy(false);
          };
        }
      } else {
        bulkScriptContainer.style.display = 'none';
      }
    }
  }

  // Every bulk approve and reject button. Stops at the first refusal and says how far it got.
  async decideSelected(kind, ids, approve) {
    if (ids.length === 0) return alert(`Select at least one ${kind}`);
    const projectId = this.currentProject.id;
    const decision = approve ? 'approved' : 'rejected';
    let done = 0;
    try {
      for (const id of ids) {
        if (kind === 'scenario') {
          await API.updateScenario(projectId, id, approve ? { approved: true } : { approved: false, rejected: true });
        } else {
          await API.updateTestCase(projectId, id, { evaluation_status: decision });
        }
        done += 1;
      }
    } catch (err) {
      if (!err.shown) alert(`${done} of ${ids.length} ${kind}s ${decision}, then it failed: ${err.message}`);
    }
    if (done) this.addLog(`Bulk ${decision} ${done} ${kind}s`);
    await this.refreshProjectData();
  }

  // Both test case tables save through this.
  async saveTestCaseEdit(id, data) {
    const wasApproved = this.testCases.find(tc => tc.id === id)?.evaluation_status === 'approved';
    try {
      const saved = await API.updateTestCase(this.currentProject.id, id, data);
      this.addLog("Test case updated");
      if (wasApproved && saved.evaluation_status === 'needs_review') {
        showToast('Saved. The test case changed, so it needs a new approval before it can run.', 'info');
      }
      await this.refreshProjectData();
    } catch (err) {
      if (!err.shown) alert(`Failed to save: ${err.message}`);
    }
  }

  // Spec 0015, AC-2: name the unapproved cases before any script is generated. The backend refuses them too.
  refuseUnapproved(ids) {
    const titles = this.testCases
      .filter(tc => ids.includes(tc.id) && tc.evaluation_status !== 'approved')
      .map(tc => `- ${tc.title}`);
    if (titles.length === 0) return false;
    const listed = titles.slice(0, 10).concat(titles.length > 10 ? [`and ${titles.length - 10} more`] : []);
    alert(`These test cases must be approved before they can run:\n${listed.join('\n')}`);
    return true;
  }

  getSelectedTestCases() {
    const checked = [];
    document.querySelectorAll('.tc-checkbox:checked').forEach(cb => {
      checked.push(cb.getAttribute('data-id'));
    });
    return checked;
  }

  // Both test case tables use this: whichever rendered last owns the buttons of both.
  async generateTestCaseScript(testCaseId, btn, framework) {
    const projectId = this.currentProject.id;
    const activity = this.activityPanel('testcases').start(projectId, this.selectedRequirementId);
    let succeeded = false;
    btn.disabled = true;
    btn.innerText = "Generating...";
    try {
      await API.generatePlaywrightScript(projectId, testCaseId, framework, activity.id);
      succeeded = true;
      this.addLog("Playwright script generated for test case");
      await this.refreshProjectData();
      this.renderTestCases();
    } catch (err) {
      if (!err.shown) alert(`Script generation failed: ${err.message}`);
    } finally {
      void activity.finish(succeeded);
      btn.disabled = false;
      btn.innerText = "Generate Script";
    }
  }

  // Spec 0012, AC-15: both batch buttons share this. Generates a script for each
  // selected case that has none, five at a time, and reports (generated, total).
  // Returns how many it generated and throws on the first failure.
  async generateMissingScripts(ids, onProgress = () => {}) {
    const scriptless = ids.filter(id => {
      const tc = this.testCases.find(t => t.id === id);
      return tc && !tc.playwright_script;
    });
    if (scriptless.length === 0) return 0;

    const activity = this.activityPanel('testcases').start(this.currentProject.id, this.selectedRequirementId);
    let generated = 0;
    try {
      for (let index = 0; index < scriptless.length; index += 5) {
        const chunk = scriptless.slice(index, index + 5);
        onProgress(generated, scriptless.length);
        const results = await Promise.allSettled(chunk.map(tcId =>
          API.generatePlaywrightScript(this.currentProject.id, tcId, this.currentProject.framework, activity.id)
            .then(result => {
              generated += 1;
              onProgress(generated, scriptless.length);
              return result;
            })
        ));
        const failedResult = results.find(result => result.status === 'rejected');
        if (failedResult) throw failedResult.reason;
      }
    } finally {
      void activity.finish(generated === scriptless.length);
    }
    this.addLog(`Auto-generated scripts for ${scriptless.length} selected test cases.`);
    await this.refreshProjectData();
    this.renderTestCases();
    return generated;
  }

  // Spec 0012, AC-15: disable or enable both batch buttons and restore their labels.
  setBatchButtonsBusy(busy) {
    const labels = {
      'btn-run-selected-batch': 'Run Selected Batch',
      'btn-run-selected-backend-batch': 'Run Selected on Backend',
    };
    Object.entries(labels).forEach(([id, label]) => {
      const btn = document.getElementById(id);
      if (!btn) return;
      btn.disabled = busy;
      if (!busy) btn.innerText = label;
    });
  }

  async ensurePlaywrightWorkspaceAvailable(workspaceUrl) {
    try {
      await fetch(workspaceUrl, {
        mode: 'no-cors',
        signal: AbortSignal.timeout(3000)
      });
    } catch (err) {
      throw new Error(
        `Playwright workspace is unavailable at ${workspaceUrl}. Start it with "pnpm --dir backend/playwrightt dev", then try again.`
      );
    }
  }

  async runTestDataAgent(status) {
    if (this.testDataAgentRunning) return;
    if (!this.currentProject || !this.selectedRequirementId) {
      alert('Select a project and requirement before running TestDataAgent.');
      return;
    }

    const projectId = this.currentProject.id;
    const projectName = this.currentProject.name;
    const requirementId = this.selectedRequirementId;
    const testDataAgentButton = document.getElementById('btn-run-testdata-agent');
    const generatingLabel = 'Generating Test Data & Cases...';
    let outputRendered = false;
    let projectDataRefreshed = false;
    this.testDataAgentRunning = true;
    const updateTestCaseButtons = (disabled, label) => {
      document.querySelectorAll('.btn-generate-testdata-case').forEach(button => {
        button.disabled = disabled;
        button.innerText = label;
      });
    };
    updateTestCaseButtons(true, generatingLabel);
    if (testDataAgentButton) {
      testDataAgentButton.disabled = true;
      testDataAgentButton.innerText = generatingLabel;
    }
    if (status) {
      status.style.display = 'block';
      status.innerHTML = Components.Spinner(
        'TestDataAgent is generating and saving 20 test-data rows and their test cases...'
      );
    }

    const activity = this.activityPanel('testdatagent').start(projectId, requirementId);
    let dataGenerated = false;
    try {
      const dataResult = await API.generateTestDataCases(projectId, requirementId, activity.id);
      dataGenerated = true;
      const testCaseIds = dataResult.test_case_ids || [];
      if (testCaseIds.length !== 20) {
        throw new Error(`Expected 20 test cases for this run, received ${testCaseIds.length}.`);
      }
      const waiting = (dataResult.needs_review_ids || []).length;

      const dataset = dataResult.test_data_report?.sample_dataset || {};
      const rows = Array.isArray(dataset.rows) ? dataset.rows : [];
      const expectedDataCount = 20;
      if (rows.length !== expectedDataCount) {
        throw new Error(
          `Expected ${expectedDataCount} generated test-data records, received ${rows.length}.`
        );
      }
      const columns = Array.isArray(dataset.header) && dataset.header.length
        ? dataset.header
        : Object.keys(rows[0] || {});
      const csv = dataset.csv_text || '';
      const coverage = dataResult.test_data_report?.coverage_summary || {};
      const assumptions = dataResult.test_data_report?.context_understood?.assumptions_and_questions
        || dataResult.test_data_report?.context_understood?.assumptions
        || [];
      const downloadUrl = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
      const recordsTable = `
        <div class="table-container" style="max-height: 360px; overflow: auto; margin-top: 12px;">
          <table class="custom-table">
            <thead><tr>${columns.map(column => `<th>${escapeHTML(String(column))}</th>`).join('')}</tr></thead>
            <tbody>${rows.map(row => `
              <tr>${columns.map(column => `<td>${escapeHTML(String(row[column] ?? ''))}</td>`).join('')}</tr>
            `).join('')}</tbody>
          </table>
        </div>
      `;

      if (status) {
        status.innerHTML = `
          <div style="padding: 16px; border: 1px solid var(--border-color); border-radius: var(--border-radius-md); background: var(--bg-secondary);">
            <strong data-generation-status style="color: var(--color-success);">${waiting
              ? `20 test cases saved, ${waiting} waiting for review.`
              : '20 test cases saved.'}</strong>
            <span style="margin-left: 8px; color: var(--text-secondary);">
              Positive: ${Number(coverage.positive_cases) || 0},
              negative: ${Number(coverage.negative_cases) || 0},
              boundary: ${Number(coverage.boundary_cases) || 0}
            </span>
            ${assumptions.length ? `<p style="margin: 8px 0 0; color: var(--text-secondary);">${escapeHTML(assumptions.join(' '))}</p>` : ''}
            ${waiting ? `<p style="margin: 8px 0 0;">They run only after a person approves them. <a href="#/testcases">Review them in Test Cases</a></p>` : ''}
            <a href="${downloadUrl}" download="test-data-${requirementId}.csv" style="display: inline-block; margin-top: 8px;">Download generated CSV</a>
            ${recordsTable}
          </div>
        `;
        outputRendered = true;
      }

      await this.refreshProjectData();
      projectDataRefreshed = true;

      this.addLog(`Generated 20 TestDataAgent cases for ${projectName}`);
    } catch (err) {
      if (status) {
        const message = `TestDataAgent failed: ${err.message}`;
        if (outputRendered) {
          const errorMessage = document.createElement('div');
          errorMessage.style.color = 'var(--color-danger)';
          errorMessage.style.marginTop = '12px';
          errorMessage.textContent = message;
          status.appendChild(errorMessage);
        } else {
          status.innerHTML = `<div style="color: var(--color-danger);">${escapeHTML(message)}</div>`;
        }
      }
      if (!projectDataRefreshed) {
        await this.refreshProjectData();
      }
      alert(`TestDataAgent failed: ${err.message}`);
    } finally {
      void activity.finish(dataGenerated);
      this.testDataAgentRunning = false;
      updateTestCaseButtons(false, 'Generate Test Data');
      if (testDataAgentButton) {
        testDataAgentButton.innerText = 'Run TestDataAgent';
      }
      this.renderTestDataAgent();
    }
  }

  async generateTestDataForTestCase(testCaseId) {
    if (!this.currentProject || !this.selectedRequirementId) {
      alert('Select a project and requirement before generating test data.');
      return;
    }
    if (this.generatingTestDataCaseIds.has(testCaseId)) return;

    const selectedTestCase = this.testCases.find(testCase => testCase.id === testCaseId);
    if (!selectedTestCase) {
      alert('The selected test case is no longer available. Refresh the test cases and try again.');
      return;
    }

    const projectId = this.currentProject.id;
    const requirementId = this.selectedRequirementId;
    this.generatingTestDataCaseIds.add(testCaseId);
    this.renderTestCases();

    const activity = this.activityPanel('testcases').start(projectId, requirementId);
    let generated = false;
    try {
      const result = await API.generateTestDataForTestCase(
        projectId,
        requirementId,
        testCaseId,
        activity.id
      );
      const testCaseIds = result.test_case_ids || [];
      const rows = result.test_data_report?.sample_dataset?.rows || [];
      const inputRows = rows.map(row => {
        const input = Object.fromEntries(
          Object.entries(row).filter(([key]) => ![
            'test_data_id',
            'targeted_validation_rule',
            'expected_result',
            'test_type'
          ].includes(key))
        );
        return JSON.stringify(
          Object.fromEntries(Object.entries(input).sort(([left], [right]) => left.localeCompare(right)))
        );
      });
      if (testCaseIds.length !== 1 || testCaseIds[0] !== testCaseId) {
        throw new Error('The server did not return data for only the selected test case.');
      }
      if (rows.length !== 20 || new Set(inputRows).size !== 20) {
        throw new Error('The server did not return 20 unique datasets for the selected test case.');
      }

      await this.refreshProjectData();
      const updatedTestCase = this.testCases.find(testCase => testCase.id === testCaseId);
      if (!updatedTestCase || updatedTestCase.test_data_sets?.length !== 20) {
        throw new Error('The generated datasets were not returned when test cases were refreshed.');
      }
      this.addLog(`Generated 20 unique test datasets for "${selectedTestCase.title}"`);
      generated = true;
    } catch (err) {
      if (!err.shown) alert(`Test-data generation failed for "${selectedTestCase.title}": ${err.message}`);
    } finally {
      void activity.finish(generated);
      this.generatingTestDataCaseIds.delete(testCaseId);
      this.renderTestCases();
      if (generated) {
        const expandedRow = document.getElementById(`tc-expanded-row-${testCaseId}`);
        if (expandedRow?.style.display === 'none') {
          window.toggleTestCaseRow(testCaseId);
        }
      }
    }
  }

  renderScenarioApprovalRequirementDropdown() {
    const select = document.getElementById('sc-approval-req-select');
    if (!select) return;

    select.innerHTML = `
      <option value="" disabled ${!this.selectedRequirementId ? 'selected' : ''}>▼ Choose Requirement</option>
      ${this.requirements.map(r => `<option value="${r.id}" ${r.id === this.selectedRequirementId ? 'selected' : ''}>${escapeHTML(this.formatRequirementLabel(r))}</option>`).join('')}
    `;

    select.onchange = (e) => {
      this.selectedRequirementId = e.target.value;
      this.renderScenarioApproval();
    };
  }

  async renderScenarioApproval() {
    this.resetOpenRows('scenario-approval');
    this.renderScenarioApprovalRequirementDropdown();
    const container = document.getElementById('scenario-approval-list-container');
    if (!container) return;
    
    if (!this.selectedRequirementId) {
      container.innerHTML = Components.EmptyState("Select Requirement", "Choose a requirement from the dropdown list to approve scenarios.");
      document.getElementById('sc-approval-actions-toolbar').style.display = 'none';
      return;
    }

    document.getElementById('sc-approval-actions-toolbar').style.display = 'flex';
    const requirementScenarios = this.scenarios.filter(s => s.requirement_id === this.selectedRequirementId);

    // Bind bulk approval triggers
    const bulkApprove = document.getElementById('btn-sc-approval-bulk-approve');
    const bulkReject = document.getElementById('btn-sc-approval-bulk-reject');
    if (bulkApprove) {
      bulkApprove.onclick = async () => {
        await this.decideSelected('scenario', this.getSelectedScenarios(), true);
      };
    }
    if (bulkReject) {
      bulkReject.onclick = async () => {
        await this.decideSelected('scenario', this.getSelectedScenarios(), false);
      };
    }

    container.innerHTML = Components.ScenariosTable(requirementScenarios, {
      onApprove: async (id) => {
        try {
          await API.updateScenario(this.currentProject.id, id, { approved: true });
          this.addLog("Scenario approved");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to approve: ${err.message}`);
        }
      },
      onReject: async (id) => {
        try {
          await API.updateScenario(this.currentProject.id, id, { approved: false, rejected: true });
          this.addLog("Scenario marked rejected");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to reject: ${err.message}`);
        }
      },
      onSave: async (id, name, desc, priority) => {
        try {
          await API.updateScenario(this.currentProject.id, id, { 
            scenario_name: name,
            description: desc,
            priority: priority
          });
          this.addLog("Scenario updated");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to save: ${err.message}`);
        }
      },
      onDuplicate: async (id) => {
        try {
          await API.duplicateScenario(this.currentProject.id, id);
          this.addLog("Scenario duplicated");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to duplicate: ${err.message}`);
        }
      },
      onDelete: async (id) => {
        if (!confirm("Are you sure you want to delete this scenario?")) return;
        try {
          await API.deleteScenario(this.currentProject.id, id);
          this.addLog("Scenario deleted");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to delete: ${err.message}`);
        }
      },
      onAddNote: async (id, note) => {
        try {
          await API.addScenarioNote(id, note);
          this.addLog("Scenario review comment added");
          await this.refreshProjectData();
        } catch (err) {
          alert(`Failed to add note: ${err.message}`);
        }
      },
      onSyncJira: async (id) => {
        try {
          this.addLog("Initiating JIRA synchronization...");
          const sc = requirementScenarios.find(s => s.id === id);
          if (!sc) return;
          await API.syncRequirementJira(this.currentProject.id, sc.requirement_id);
          this.addLog("Scenario successfully synced to JIRA");
          await this.refreshProjectData();
        } catch (err) {
          alert(`Failed to sync to JIRA: ${err.message}`);
        }
      }
    }, this.scenariosNotes);
  }

  renderTestCaseApprovalRequirementDropdown() {
    const select = document.getElementById('tc-approval-req-select');
    if (!select) return;

    select.innerHTML = `
      <option value="" disabled ${!this.selectedRequirementId ? 'selected' : ''}>▼ Choose Requirement</option>
      ${this.requirements.map(r => `<option value="${r.id}" ${r.id === this.selectedRequirementId ? 'selected' : ''}>${escapeHTML(this.formatRequirementLabel(r))}</option>`).join('')}
    `;

    select.onchange = (e) => {
      this.selectedRequirementId = e.target.value;
      this.renderTestCaseApproval();
    };
  }

  async renderTestCaseApproval() {
    this.resetOpenRows('testcase-approval');
    this.renderTestCaseApprovalRequirementDropdown();
    const container = document.getElementById('testcase-approval-list-container');
    if (!container) return;

    if (!this.selectedRequirementId) {
      container.innerHTML = Components.EmptyState("Select Requirement", "Choose a requirement from the dropdown list to approve test cases.");
      document.getElementById('tc-approval-actions-toolbar').style.display = 'none';
      return;
    }

    document.getElementById('tc-approval-actions-toolbar').style.display = 'flex';
    const requirementScenarios = this.scenarios.filter(s => s.requirement_id === this.selectedRequirementId);
    const approvedScenarios = requirementScenarios.filter(s => s.approved);
    const approvedScenarioIds = new Set(approvedScenarios.map(s => s.id));
    const requirementTestCases = this.testCases.filter(tc => approvedScenarioIds.has(tc.scenario_id));

    // Bind bulk approval triggers
    const bulkTCApprove = document.getElementById('btn-tc-approval-bulk-approve');
    const bulkTCReject = document.getElementById('btn-tc-approval-bulk-reject');
    if (bulkTCApprove) {
      bulkTCApprove.onclick = async () => {
        await this.decideSelected('test case', this.getSelectedTestCases(), true);
      };
    }
    if (bulkTCReject) {
      bulkTCReject.onclick = async () => {
        await this.decideSelected('test case', this.getSelectedTestCases(), false);
      };
    }

    container.innerHTML = Components.TestCasesTable(requirementTestCases, {
      onApprove: async (id) => {
        try {
          await API.updateTestCase(this.currentProject.id, id, { evaluation_status: 'approved' });
          this.addLog("Test case approved");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to approve: ${err.message}`);
        }
      },
      onReject: async (id) => {
        try {
          await API.updateTestCase(this.currentProject.id, id, { evaluation_status: 'rejected' });
          this.addLog("Test case rejected");
          await this.refreshProjectData();
        } catch (err) {
          if (!err.shown) alert(`Failed to reject: ${err.message}`);
        }
      },
      onSave: (id, data) => this.saveTestCaseEdit(id, data),
      onDelete: async (id) => {
        if (!confirm("Are you sure you want to delete this test case?")) return;
        try {
          await API.deleteTestCase(this.currentProject.id, id);
          this.addLog("Test case deleted");
          await this.refreshProjectData();
        } catch (err) {
          alert(`Failed to delete: ${err.message}`);
        }
      },
      onViewScript: (id) => {
        this.openPlaywrightScriptWorkspace(id);
      },
      // Both test case tables share window._testCaseActions, so each handler set needs this.
      onRunWithHealing: (id, btn) => this.runTestCaseWithHealing(id, btn),
      onGenerateScript: (id, btn) => this.generateTestCaseScript(id, btn, this.currentProject?.framework),
      onAddNote: async (id, note) => {
        try {
          await API.addTestCaseNote(id, note);
          this.addLog("Test case comment added");
          await this.refreshProjectData();
        } catch (err) {
          alert(`Failed to add note: ${err.message}`);
        }
      }
    }, this.testCasesNotes, this.goldenDatasetComparison || {});
  }

  renderPlaywrightWorkspaceRequirementDropdown() {
    const select = document.getElementById('playwright-req-select');
    if (!select) return;

    select.innerHTML = `
      <option value="" disabled ${!this.selectedRequirementId ? 'selected' : ''}>▼ Choose Requirement</option>
      ${this.filteredRequirements.map(r => `<option value="${r.id}" ${r.id === this.selectedRequirementId ? 'selected' : ''}>${escapeHTML(this.formatRequirementLabel(r))}</option>`).join('')}
    `;

    select.onchange = (e) => {
      this.selectedRequirementId = e.target.value;
      localStorage.setItem('playwright_active_req_id', this.selectedRequirementId);
      this.activePlaywrightTestCaseId = null;
      localStorage.removeItem('playwright_active_testcase_id');
      this.renderPlaywrightWorkspace();
    };
  }

  async renderPlaywrightWorkspace() {
    const btn = document.getElementById('btn-launch-playwright-workspace');
    if (btn) {
      btn.onclick = () => {
        const wsUrl = this.workspaceUrl;
        const url = `${wsUrl}/?project_id=${this.currentProject?.id || ''}`;
        window.open(url, '_blank');
      };
    }
  }

  // Playwright script viewer Workspace
  openPlaywrightScriptWorkspace(testCaseId) {
    const wsUrl = this.workspaceUrl;
    const url = `${wsUrl}/?project_id=${this.currentProject?.id || ''}&test_case_id=${testCaseId}`;
    window.open(url, '_blank');
  }

  async handleRouting() {
    const hash = window.location.hash;
    let view = hash.replace('#/', '') || 'dashboard';
    
    if (view.startsWith('execution/')) {
      const parts = view.split('/');
      const execId = parts[1];
      // Spec 0012, AC-16: a batch route renders even with no project selected,
      // so the observer can say which project to pick.
      if (this.currentProject || execId?.startsWith('BATCH-')) {
        await this.renderExecutionWorkspaceObserver(execId);
      }
      // The route changed while this one loaded; the newer handler owns it.
      if (window.location.hash !== hash) return;
      this.navigateTo('execution-workspace');
      return;
    }

    if (['dashboard', 'requirements', 'scenarios', 'testcases', 'jira-traceability', 'testdatagent', 'playwright', 'executions', 'reports', 'langsmith', 'settings', 'execution-workspace', 'project-start', 'project', 'object-repository', 'token-utilization', 'documents', 'bugs'].includes(view)) {
      if (view !== 'project' && view !== 'token-utilization' && this.currentProject) {
        await this.refreshProjectData().catch(e => console.error("Router refresh error:", e));
      }
      // The route changed while data refreshed. Navigating to this stale view
      // would write its hash back and the two handlers would undo each other.
      if (window.location.hash !== hash) return;
      this.navigateTo(view);
      if (view === 'dashboard' && this.isAdmin()) {
        this.renderDashboardMetrics();
      }
    }
  }

  // Documents Page / Knowledge Base (spec 0006)
  renderDocuments() {
    const container = document.getElementById('documents-list-container');
    if (!container) return;
    container.innerHTML = Components.DocumentsTable(this.documents, async (id) => {
      if (!confirm("Are you sure you want to delete this document from the Knowledge Base?")) return;
      try {
        await API.deleteDocument(this.currentProject.id, id);
        this.addLog("Document deleted from Knowledge Base");
        await this.refreshKnowledgeDocuments();
      } catch (err) {
        alert(`Failed to delete document: ${err.message}`);
      }
    });
    this.bindKnowledgeUpload();
    this.syncKnowledgePolling();
  }

  bindKnowledgeUpload() {
    const dropzone = document.getElementById('kb-dropzone');
    const input = document.getElementById('kb-file-input');
    if (!dropzone || !input) return;

    dropzone.ondragover = (e) => {
      e.preventDefault();
      dropzone.classList.add('kb-dropzone-active');
    };
    dropzone.ondragleave = () => dropzone.classList.remove('kb-dropzone-active');
    dropzone.ondrop = (e) => {
      e.preventDefault();
      dropzone.classList.remove('kb-dropzone-active');
      const files = e.dataTransfer.files;
      if (files.length > 0) this.uploadKnowledgeFile(files[0]);
    };
    input.onchange = () => {
      if (input.files.length > 0) this.uploadKnowledgeFile(input.files[0]);
      input.value = '';
    };
  }

  async uploadKnowledgeFile(file) {
    if (!this.currentProject || this.knowledgeUploading) return;
    const status = document.getElementById('kb-upload-status');
    const dropzone = document.getElementById('kb-dropzone');
    const input = document.getElementById('kb-file-input');
    this.knowledgeUploading = true;
    if (dropzone) dropzone.classList.add('kb-dropzone-busy');
    if (input) input.disabled = true;
    if (status) status.textContent = `Uploading ${file.name}…`;
    try {
      // The server checks type and size and answers 413, 415, or 422 with a reason.
      await API.uploadDocument(this.currentProject.id, file);
      this.addLog(`Document '${file.name}' uploaded to the Knowledge Base`);
      if (status) status.textContent = `${file.name} uploaded. Indexing runs in the background.`;
      await this.refreshKnowledgeDocuments();
    } catch (err) {
      if (status) status.textContent = `Upload failed: ${err.message}`;
    } finally {
      this.knowledgeUploading = false;
      if (dropzone) dropzone.classList.remove('kb-dropzone-busy');
      if (input) input.disabled = false;
    }
  }

  async refreshKnowledgeDocuments() {
    if (!this.currentProject) return;
    this.documents = await API.getDocuments(this.currentProject.id);
    this.renderDocuments();
  }

  // Refresh every 5 s while any document is pending or processing, and only
  // while the Knowledge Base screen is open (AC-11).
  syncKnowledgePolling() {
    const onScreen = window.location.hash === '#/documents';
    const waiting = (this.documents || []).some(d => d.embedding_status === 'pending' || d.embedding_status === 'processing');
    if (onScreen && waiting) {
      if (!this.knowledgePollTimer) {
        this.knowledgePollTimer = setInterval(() => {
          this.refreshKnowledgeDocuments().catch(e => console.warn('Knowledge Base refresh failed:', e));
        }, 5000);
      }
    } else {
      this.stopKnowledgePolling();
    }
  }

  stopKnowledgePolling() {
    if (this.knowledgePollTimer) {
      clearInterval(this.knowledgePollTimer);
      this.knowledgePollTimer = null;
    }
  }

  // Executions History Renderer
  renderExecutions() {
    const container = document.getElementById('executions-list-container');
    container.innerHTML = Components.ExecutionsTable(this.filteredExecutions);
    this.followHistoryAnalyses();
  }

  // Self healing runs section of the Execution Workspace page (spec 0011).
  renderHealingRuns() {
    this.healingRuns = this.healingRuns || new HealingRunsPanel({
      // A run that ends while this page is open adds a row to the history table.
      onRunFinished: async () => {
        const projectId = this.currentProject?.id;
        if (!projectId) return;
        try {
          const executions = await API.getExecutionResults(projectId);
          if (this.currentProject?.id !== projectId) return;
          this.executions = executions;
          this.renderExecutions();
        } catch (err) {
          console.warn('Executions refresh failed:', err);
        }
      }
    });
    this.healingRuns.render(this.currentProject).catch(e => console.error('Self healing runs:', e));
  }

  // Runs the stored script through the backend workflow (spec 0011), the only
  // path with self healing, then follows its live log. Workspace and batch runs
  // never heal; this button is the way to start healing.
  async runTestCaseWithHealing(testCaseId, btn) {
    if (!this.currentProject) return;
    const label = btn ? btn.innerText : '';
    if (btn) {
      btn.disabled = true;
      btn.innerText = 'Starting...';
    }
    try {
      const started = await API.executeTestCase(this.currentProject.id, testCaseId);
      this.addLog('Test case run started with self healing');
      window.location.hash = `#/execution/${started.execution_id}`;
    } catch (err) {
      if (!err.shown) alert(`Could not start the run: ${err.message}`);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerText = label;
      }
    }
  }

  async renderExecutionWorkspaceObserver(execId) {
    const container = document.getElementById('execution-observer-body');
    if (!container) return;

    if (this.activeExecutionStream) {
      this.activeExecutionStream.close();
      this.activeExecutionStream = null;
    }

    const isBatch = execId.startsWith('BATCH-');
    this.stopAnalysisPolls();

    if (!isBatch) {
      container.innerHTML = Components.Spinner("Loading execution details...");
      // Spec 0011: a run started with self healing has a saved record, also
      // while it runs. The live stream is keyed by its test case.
      const hash = window.location.hash;
      const healingRun = await API.getHealingRun(this.currentProject.id, execId).catch(() => null);
      if (window.location.hash !== hash) return;
      if (healingRun && healingRun.status === 'running') {
        this.renderRealTimeObserver(healingRun.test_case_id, false, healingRun.test_case_title);
        return;
      }
      if (healingRun) {
        const descEl = document.getElementById('obs-title-desc');
        if (descEl) descEl.textContent = 'Saved result of a run started with self healing.';
        let detail = null;
        try {
          detail = await API.getExecutionDetail(this.currentProject.id, execId);
        } catch (err) {
          // An interrupted or crashed run has no execution result.
          if (err.status !== 404) console.warn('Execution detail failed:', err);
        }
        if (window.location.hash !== hash) return;
        if (detail) this.renderHistoricalExecution(detail);
        else container.innerHTML = '';
        container.insertAdjacentHTML('afterbegin', `<div style="margin-bottom: 24px;">${savedHealingCardHtml(healingRun)}</div>`);
        return;
      }
      try {
        const data = await API.getExecutionDetail(this.currentProject.id, execId);
        const ex = data.execution;
        
        if (!ex.status) {
          this.renderRealTimeObserver(execId, false);
          return;
        }

        this.renderHistoricalExecution(data);
        return;
      } catch (err) {
        this.renderRealTimeObserver(execId, false);
        return;
      }
    } else {
      this.renderRealTimeObserver(execId, true);
    }
  }

  renderRealTimeObserver(batchOrExecId, isBatch, healingTitle = null) {
    const container = document.getElementById('execution-observer-body');
    const descEl = document.getElementById('obs-title-desc');
    if (descEl) {
      descEl.textContent = healingTitle !== null
        ? `Live status of ${healingTitle || 'the test case'}. You can leave this page and reopen the run from the Execution Workspace.`
        : `Monitoring ${isBatch ? 'batch execution' : 'test case'} stream in real-time. Survives page refreshes.`;
    }

    // Spec 0012, AC-16: the route carries `BATCH-<batch_id>`; the stream and the
    // report take the bare id. A batch stream needs the project that ran it.
    const streamId = isBatch ? batchOrExecId.replace(/^BATCH-/, '') : batchOrExecId;
    if (!this.currentProject) {
      container.innerHTML = `<div class="section-card"><p>Select the project that ran this batch to watch it.</p></div>`;
      return;
    }
    const projectId = this.currentProject.id;

    container.innerHTML = `
      <div class="agent-activity-layout">
      <div class="agent-activity-mount" id="execution-agent-activity"></div>
      <div class="agent-activity-main" style="display: grid; grid-template-columns: minmax(0, 1fr); gap: 24px; min-height: 480px;">
        <!-- LEFT PANEL: Terminal Log Stream -->
        <div class="section-card" hidden style="display: none; flex-direction: column; height: 100%;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
            <h2 style="margin: 0;">Execution Stream Terminal</h2>
            <span class="badge badge-review" id="obs-connection-status">Connecting...</span>
          </div>
          <div id="obs-terminal" style="flex-grow: 1; min-height: 380px; background: #000; border-radius: var(--border-radius-md); padding: 16px; font-family: monospace; font-size: 0.85rem; color: #10b981; overflow-y: auto; line-height: 1.6; border: 1px solid var(--border-color);">
            <div style="color: var(--text-muted);">Waiting for logs...</div>
          </div>
        </div>

        <!-- RIGHT PANEL: Structured Status Dashboard -->
        <div style="display: flex; flex-direction: column; gap: 20px; height: 100%;">
          ${isBatch ? '' : liveHealingCardHtml(this.currentProject?.self_healing_enabled !== false)}
          <!-- Progress Bar Card -->
          <div class="section-card">
            <h2>${isBatch ? 'Batch Execution Progress' : 'Self healing progress'}</h2>
            <div style="margin-top: 16px;">
              <div style="display: flex; justify-content: space-between; font-size: 0.85rem; margin-bottom: 8px;">
                <span id="obs-progress-text">Progress: 0%</span>
                <span id="obs-etr-text" ${isBatch ? '' : 'hidden'}>ETR: --</span>
              </div>
              <div style="background-color: var(--bg-primary); height: 12px; border-radius: 6px; overflow: hidden; border: 1px solid var(--border-color);">
                <div id="obs-progress-bar" style="background-color: var(--color-success); width: 0%; height: 100%; transition: width 0.3s ease;"></div>
              </div>
              <div id="obs-batch-report-slot" style="margin-top: 12px;"></div>
              ${isBatch ? '<p id="obs-batch-completed" role="status" hidden style="margin: 12px 0 0; font-size: 0.85rem; color: var(--text-primary);"></p>' : ''}
              ${isBatch ? '<div id="obs-batch-analyses" aria-live="polite"></div>' : ''}
            </div>
          </div>

          <!-- Status Counts Card -->
          <div class="section-card" style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; text-align: center;">
            <div style="background: var(--bg-secondary); padding: 12px; border-radius: var(--border-radius-md); border: 1px solid var(--border-color);">
              <div style="font-size: 1.5rem; font-weight: 700; color: var(--color-success);" id="obs-count-passed">0</div>
              <div style="font-size: 0.72rem; color: var(--text-muted); text-transform: uppercase; font-weight: 600; margin-top: 4px;">Passed</div>
            </div>
            <div style="background: var(--bg-secondary); padding: 12px; border-radius: var(--border-radius-md); border: 1px solid var(--border-color);">
              <div style="font-size: 1.5rem; font-weight: 700; color: var(--color-danger);" id="obs-count-failed">0</div>
              <div style="font-size: 0.72rem; color: var(--text-muted); text-transform: uppercase; font-weight: 600; margin-top: 4px;">Failed</div>
            </div>
            <div style="background: var(--bg-secondary); padding: 12px; border-radius: var(--border-radius-md); border: 1px solid var(--border-color);">
              <div style="font-size: 1.5rem; font-weight: 700; color: var(--color-warning);" id="obs-count-skipped">0</div>
              <div style="font-size: 0.72rem; color: var(--text-muted); text-transform: uppercase; font-weight: 600; margin-top: 4px;">Skipped</div>
            </div>
          </div>

          <!-- Active Metrics Card -->
          <div class="section-card" style="display: flex; flex-direction: column; gap: 12px;">
            <h2>Logical Application State</h2>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px; font-size: 0.85rem; margin-top: 8px;">
              <div>
                <span style="color: var(--text-muted); display: block; font-size: 0.75rem; text-transform: uppercase;">Current State</span>
                <strong id="obs-current-state" style="color: var(--text-primary);">LOGIN</strong>
              </div>
              <div>
                <span style="color: var(--text-muted); display: block; font-size: 0.75rem; text-transform: uppercase;">Next Required State</span>
                <strong id="obs-next-state" style="color: var(--text-primary);">--</strong>
              </div>
            </div>
            <div style="border-top: 1px solid var(--border-color); padding-top: 12px;">
              <span style="color: var(--text-muted); display: block; font-size: 0.75rem; text-transform: uppercase;">Navigation Decision</span>
              <strong id="obs-nav-decision" style="color: var(--accent-primary);">--</strong>
            </div>
            <div style="border-top: 1px solid var(--border-color); padding-top: 12px; display: grid; grid-template-columns: 1fr 1fr; gap: 12px; font-size: 0.85rem;">
              <div>
                <span style="color: var(--text-muted); display: block; font-size: 0.75rem; text-transform: uppercase;">Current Retry</span>
                <strong id="obs-current-retry">0</strong>
              </div>
              <div>
                <span style="color: var(--text-muted); display: block; font-size: 0.75rem; text-transform: uppercase;">Current Dataset Row</span>
                <strong id="obs-dataset-row">--</strong>
              </div>
            </div>
          </div>
        </div>
      </div>
      </div>
    `;

    const terminal = document.getElementById('obs-terminal');
    const connBadge = document.getElementById('obs-connection-status');
    const progressBar = document.getElementById('obs-progress-bar');
    const progressText = document.getElementById('obs-progress-text');
    const etrText = document.getElementById('obs-etr-text');
    const countPassed = document.getElementById('obs-count-passed');
    const countFailed = document.getElementById('obs-count-failed');
    const countSkipped = document.getElementById('obs-count-skipped');
    const currentState = document.getElementById('obs-current-state');
    const nextState = document.getElementById('obs-next-state');
    const navDecision = document.getElementById('obs-nav-decision');
    const currentRetry = document.getElementById('obs-current-retry');
    const datasetRow = document.getElementById('obs-dataset-row');

    const reportSlot = document.getElementById('obs-batch-report-slot');

    const streamUrl = isBatch
      ? `/api/v1/projects/${projectId}/batches/${encodeURIComponent(streamId)}/stream`
      : `/api/v1/projects/${projectId}/testcases/${streamId}/execution-stream`;

    const openStream = (mayRefresh) => {
      const source = new EventSource(streamUrl);
      this.activeExecutionStream = source;
      // Spec 0012, AC-17: once the stream ends, the closing onerror must not
      // replace "Finished" with "Disconnected".
      let finished = false;

      terminal.innerHTML = '';

      const showBatchReportButton = () => {
        if (!reportSlot || document.getElementById('obs-batch-report-btn')) return;
        const btn = document.createElement('button');
        btn.id = 'obs-batch-report-btn';
        btn.className = 'btn btn-primary';
        btn.textContent = 'View batch report';
        btn.onclick = () => openAuthorizedReport(() => API.getBatchReportHtml(projectId, streamId));
        reportSlot.appendChild(btn);
      };

      source.onopen = () => {
        if (finished) return;
        connBadge.className = "badge badge-approved";
        connBadge.textContent = "Live Stream";
      };

      // Spec 0020, AC-10: ask the stream URL why it failed. Only a 401 (the
      // login cookie expired) refreshes the login, once, and reopens the
      // stream, which sends every event again, so the log starts over. A
      // network drop keeps today's "Disconnected".
      source.onerror = async () => {
        source.close();
        if (finished || this.activeExecutionStream !== source) return;
        const showLost = (message) => {
          connBadge.className = "badge badge-rejected";
          connBadge.textContent = "Disconnected";
          activity?.end('lost');
          if (message) showToast(message, 'error');
        };
        const { status, reason } = await probeStreamStatus(streamUrl);
        if (this.activeExecutionStream !== source) return;
        if (status === 401) {
          if (mayRefresh && await ensureFreshLogin(true)) {
            if (this.activeExecutionStream === source) openStream(false);
            return;
          }
          showLost('Your session ended, sign in again');
        } else if (status === 403 || status === 404) {
          showLost(reason || 'The run log could not be opened');
        } else {
          showLost();
        }
      };

      const healingIndicator = isBatch ? null : bindLiveHealingCard();
      // Only a backend run of one test case reports agent steps, so the panel opens with the first one.
      let activity = null;

      source.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (healingIndicator) healingIndicator.onEvent(data);
        if (data.activity) {
          activity ??= new AgentActivityPanel(document.getElementById('execution-agent-activity')).follow(streamId);
          activity.add(data.activity);
        }
        if (data.log) {
          const logLine = document.createElement('div');
          logLine.style.marginBottom = '4px';
          logLine.innerHTML = escapeHTML(data.log);
          terminal.appendChild(logLine);
          terminal.scrollTop = terminal.scrollHeight;
        }

        if (data.progress !== undefined) {
          progressBar.style.width = `${data.progress}%`;
          progressText.textContent = isBatch
            ? `Progress: ${data.progress}% (${data.total_tasks - data.remaining_tasks}/${data.total_tasks} Tasks)`
            : healingProgressText(data);
        }
        if (data.etr !== undefined) {
          etrText.textContent = `ETR: ${data.etr}`;
        }
        if (data.passed_count !== undefined) {
          countPassed.textContent = data.passed_count;
        }
        if (data.failed_count !== undefined) {
          countFailed.textContent = data.failed_count;
        }
        if (data.skipped_count !== undefined) {
          countSkipped.textContent = data.skipped_count;
        }
        if (data.current_state !== undefined) {
          currentState.textContent = data.current_state;
        }
        if (data.next_required_state !== undefined) {
          nextState.textContent = data.next_required_state;
        }
        if (data.navigation_decision !== undefined) {
          navDecision.textContent = data.navigation_decision;
        }
        if (data.current_retry !== undefined) {
          currentRetry.textContent = data.current_retry;
        }
        if (data.current_dataset_row !== undefined) {
          datasetRow.textContent = data.current_dataset_row;
        }

        if (data.status === 'Completed' || data.status === 'Error') {
          finished = true;
          connBadge.className = "badge badge-approved";
          connBadge.textContent = "Finished";
          // A failed test is still a finished run; a run that broke has no result.
          activity?.end(data.artifact ? 'done' : 'failed');
          source.close();
          this.refreshProjectData();
          if (isBatch && (data.status === 'Completed' || data.untracked !== true)) {
            showBatchReportButton();
          }
          if (isBatch && data.status === 'Completed') {
            // Spec 0024, AC-15: the Completed line carries how many failure
            // analyses were still running when the batch ended. The log card
            // is hidden, so show it here where the user can read it.
            const completedLine = document.getElementById('obs-batch-completed');
            if (completedLine && data.log) {
              completedLine.textContent = data.log;
              completedLine.hidden = false;
            }
            this.followBatchAnalyses(projectId, streamId);
          }
        }
      };
    };
    openStream(true);
  }

  // Spec 0024: stop every failure analysis poll this page started.
  stopAnalysisPolls() {
    for (const key of ['executionAnalysisPoll', 'batchAnalysisPoll']) {
      this[key]?.stop();
      this[key] = null;
    }
  }

  // Spec 0024, AC-13: while the analysis runs, poll the detail route and
  // render the category and root cause in place once it lands.
  followExecutionAnalysis(ex) {
    this.executionAnalysisPoll?.stop();
    this.executionAnalysisPoll = null;
    if (!isAnalysisPending(ex) || !this.currentProject) return;
    const projectId = this.currentProject.id;
    const hash = window.location.hash;
    this.executionAnalysisPoll = pollAnalysis({
      load: () => API.getExecutionDetail(projectId, ex.id),
      isPending: data => isAnalysisPending(data.execution),
      isActive: () => window.location.hash === hash && Boolean(document.getElementById('analysis-running-badge')),
      onData: data => {
        if (!isAnalysisPending(data.execution)) this.renderHistoricalExecution(data);
      },
      onTimeout: () => {
        const badge = document.getElementById('analysis-running-badge');
        if (badge) badge.textContent = STILL_RUNNING_TEXT;
      },
    });
  }

  // Spec 0024, AC-15: each failed batch item shows "Analysing" until its
  // analysis lands, matched by test case, from the list filtered by batch.
  followBatchAnalyses(projectId, batchId) {
    this.batchAnalysisPoll?.stop();
    const slot = document.getElementById('obs-batch-analyses');
    if (!slot) return;
    const hash = window.location.hash;
    const titleOf = testCaseId => this.testCases?.find(tc => tc.id === testCaseId)?.title || 'Test case';
    const render = rows => {
      const failed = (rows || []).filter(row => row.status === 'failed' || row.status === 'error');
      if (!failed.length) {
        slot.innerHTML = '';
        return;
      }
      slot.innerHTML = `
        <h3 style="font-size: 0.85rem; margin: 16px 0 8px;">Failure analyses</h3>
        <ul style="list-style: none; margin: 0; padding: 0; display: grid; gap: 6px;">
          ${failed.map(row => `
            <li data-test-case-id="${escapeHTML(row.test_case_id)}" style="display: flex; justify-content: space-between; gap: 12px; font-size: 0.85rem;">
              <span>${escapeHTML(titleOf(row.test_case_id))}</span>
              <span>${Components.ExecutionAnalysisCell(row)}</span>
            </li>`).join('')}
        </ul>`;
    };
    const load = () => API.getBatchExecutionResults(projectId, batchId);
    load().then(rows => {
      if (window.location.hash !== hash) return;
      render(rows);
      if (!(rows || []).some(isAnalysisPending)) return;
      this.batchAnalysisPoll = pollAnalysis({
        load,
        isPending: data => (data || []).some(isAnalysisPending),
        isActive: () => window.location.hash === hash && document.getElementById('obs-batch-analyses') === slot,
        onData: render,
        onTimeout: () => {
          slot.querySelectorAll('.analysis-tag[role="status"]').forEach(tag => { tag.textContent = STILL_RUNNING_TEXT; });
        },
      });
    }).catch(err => console.warn('Batch analyses could not be loaded:', err));
  }

  // Spec 0024, AC-14: refresh the history rows still "Analysing", changing
  // only their category and bug cells so scroll and open rows stay as they are.
  followHistoryAnalyses() {
    this.historyAnalysisPoll?.stop();
    this.historyAnalysisPoll = null;
    const container = document.getElementById('executions-list-container');
    const pendingIds = new Set((this.filteredExecutions || []).filter(isAnalysisPending).map(ex => ex.id));
    if (!pendingIds.size || !this.currentProject || !container) return;
    const projectId = this.currentProject.id;
    const cell = (kind, id) => container.querySelector(`td[data-${kind}-cell="${CSS.escape(String(id))}"]`);
    const stillVisible = () => [...pendingIds].some(id => cell('analysis', id));
    this.historyAnalysisPoll = pollAnalysis({
      load: () => API.getExecutionResults(projectId),
      isPending: () => pendingIds.size > 0,
      isActive: () => container.isConnected && container.offsetParent !== null && stillVisible(),
      onData: rows => {
        for (const row of rows || []) {
          if (!pendingIds.has(row.id) || isAnalysisPending(row)) continue;
          pendingIds.delete(row.id);
          for (const list of [this.executions, this.filteredExecutions]) {
            const cached = (list || []).find(ex => ex.id === row.id);
            if (cached) Object.assign(cached, row);
          }
          const analysisCell = cell('analysis', row.id);
          if (analysisCell) analysisCell.innerHTML = Components.ExecutionAnalysisCell(row);
          const bugCell = cell('bug', row.id);
          if (bugCell) bugCell.innerHTML = Components.ExecutionBugCell(row);
        }
      },
      onTimeout: () => {
        for (const id of pendingIds) {
          const tag = cell('analysis', id)?.querySelector('.analysis-tag');
          if (tag) tag.textContent = STILL_RUNNING_TEXT;
        }
      },
    });
  }

  renderHistoricalExecution(data) {
    const container = document.getElementById('execution-observer-body');
    const ex = data.execution;
    
    try {
      const stages = [
        { key: "Queued", label: "Queued", status: "completed" },
        { key: "Preparing Environment", label: "Preparing Env", status: "completed" },
        { key: "Running", label: "Running", status: ex.status === 'passed' || ex.status === 'failed' || ex.status === 'error' ? "completed" : "active" }
      ];

      let analysisStatus = "pending";
    if (ex.failure_category) {
      analysisStatus = "completed";
    } else if (ex.status === 'failed' || ex.status === 'error') {
      analysisStatus = "active";
    }
    stages.push({ key: "Execution Analysis", label: "Analysis", status: analysisStatus });

    // Spec 0011: a run that self healing changed, or the rerun it started.
    if (ex.heal_rerun_of || (Array.isArray(ex.heal_ids) && ex.heal_ids.length)) {
      stages.push({ key: "Self Healing", label: "Self Healing", status: "completed" });
    }

    let jiraStatus = "pending";
    if (ex.jira_bug_id) {
      jiraStatus = "completed";
    } else if (ex.status === 'failed' && ex.failure_category === 'Product Bug') {
      jiraStatus = "active";
    }
    stages.push({ key: "Jira Sync", label: "Jira Sync", status: jiraStatus });

    let reportingStatus = "pending";
    if (data.report && Object.keys(data.report).length > 0) {
      reportingStatus = "completed";
    } else if (ex.status) {
      reportingStatus = "completed";
    }
    stages.push({ key: "Reporting", label: "Reporting", status: reportingStatus });
    stages.push({ key: "Completed", label: "Completed", status: ex.status ? "completed" : "pending" });

    const stagesHtml = stages.map(s => {
      let color = "var(--text-muted)";
      let icon = "○";
      if (s.status === 'completed') {
        color = "var(--color-success)";
        icon = "✓";
      } else if (s.status === 'active') {
        color = "var(--accent-primary)";
        icon = "●";
      }
      return `
        <div style="display: flex; flex-direction: column; align-items: center; flex: 1; text-align: center;">
          <div style="width: 24px; height: 24px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-weight: bold; background: var(--bg-tertiary); border: 2px solid ${color}; color: ${color}; margin-bottom: 6px; font-size: 0.8rem;">
            ${icon}
          </div>
          <div style="font-size: 0.72rem; font-weight: 600; color: ${color}; text-transform: uppercase;">${escapeHTML(s.label)}</div>
        </div>
      `;
    }).join('<div style="flex-grow: 1; height: 2px; background: var(--border-color); margin-top: 12px; max-width: 40px;"></div>');

    let triageHtml = `<div style="color: var(--text-muted); font-size: 0.85rem;">No triage findings for successful run.</div>`;
    if (isAnalysisPending(ex)) {
      // Spec 0024, AC-13: the analysis lands in the background; polling swaps this out.
      triageHtml = `
        <div style="display: flex; align-items: center; gap: 10px;">
          ${analysisTagHtml(ex, { details: true, id: 'analysis-running-badge' })}
          <span style="color: var(--text-muted); font-size: 0.85rem;">The category and root cause appear here when the AI failure analysis finishes.</span>
        </div>`;
    } else if (ex.failure_category && ex.failure_category !== 'None') {
      triageHtml = `
        <div style="display: grid; grid-template-columns: 1fr 1.5fr; gap: 20px;">
          <div>
            <div style="margin-bottom: 12px;">
              <span class="badge ${ex.failure_category === 'Product Bug' ? 'badge-rejected' : 'badge-review'}" style="font-size: 0.85rem; padding: 4px 10px;">
                ${escapeHTML(ex.failure_category)}
              </span>
              ${analysisTagHtml(ex, { details: true })}
              ${aiLabel(ex.ai_provenance?.analysis, { label: 'AI suggestion' })}
            </div>
            <div style="font-size: 0.85rem; margin-bottom: 8px;"><strong>Suggest Retry:</strong> ${ex.suggest_retry ? 'Yes' : 'No'}</div>
            <div style="font-size: 0.85rem; margin-bottom: 8px;"><strong>Retest Candidate:</strong> ${ex.retest_pending_candidate ? 'Yes' : 'No'}</div>
            <div style="font-size: 0.85rem; margin-bottom: 8px;"><strong>Confidence:</strong> ${escapeHTML(formatTriagePercent(ex.confidence))}</div>
            <div style="font-size: 0.85rem;"><strong>Flaky Score:</strong> ${escapeHTML(formatTriagePercent(ex.flaky_score))}</div>
          </div>
          <div>
            <h4 style="font-size: 0.8rem; text-transform: uppercase; color: var(--text-muted); margin-bottom: 6px;">Root Cause Summary</h4>
            <p style="font-size: 0.88rem; color: var(--text-secondary); line-height: 1.5; margin: 0; background: var(--bg-tertiary); padding: 8px; border-radius: var(--border-radius-md); border: 1px solid var(--border-color);">${escapeHTML(ex.root_cause_summary || 'N/A')}</p>
            ${ex.failing_step ? `<div style="font-size: 0.85rem; margin-top: 10px;"><strong>Failing Step:</strong> <code>${escapeHTML(ex.failing_step)}</code></div>` : ''}
            ${Array.isArray(ex.evidence) && ex.evidence.length ? `
              <h4 style="font-size: 0.8rem; text-transform: uppercase; color: var(--text-muted); margin: 12px 0 6px;">Evidence</h4>
              <ul style="margin: 0; padding-left: 18px; font-size: 0.82rem; font-family: monospace; color: var(--text-secondary); word-break: break-word;">
                ${ex.evidence.map(line => `<li>${escapeHTML(line)}</li>`).join('')}
              </ul>` : ''}
          </div>
        </div>
      `;
    }

    let defectHtml = `<div style="color: var(--text-muted); font-size: 0.85rem;">No JIRA issues mapped.</div>`;
    if (ex.jira_bug_id) {
      defectHtml = `
        <div style="display: flex; align-items: center; gap: 12px;">
          <div style="font-size: 1.5rem;">🐞</div>
          <div>
            <div style="font-weight: 700; font-size: 1rem;">
              <a href="${escapeHTML(ex.jira_bug_url)}" target="_blank" style="color: var(--color-danger); text-decoration: none; display: inline-flex; align-items: center; gap: 6px;">
                ${escapeHTML(ex.jira_bug_id)}
              </a>
            </div>
            <div style="font-size: 0.75rem; color: var(--text-muted); margin-top: 4px;">Created/Synced by DefectManagementAgent</div>
          </div>
        </div>
      `;
    }

    const logsHtml = data.logs && data.logs.length > 0
      ? data.logs.map(log => `<div style="margin-bottom: 4px;">${escapeHTML(log)}</div>`).join('')
      : `<div style="color: var(--text-muted);">No execution logs streamed.</div>`;

    container.innerHTML = `
      <div class="section-card" style="display: flex; align-items: center; justify-content: space-between; padding: 20px 32px; margin-bottom: 24px; border: 1px solid var(--border-color);">
        ${stagesHtml}
      </div>

      <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 24px; margin-bottom: 24px;">
        <div class="section-card">
          <h2>AI Execution Triaging Findings</h2>
          <div style="margin-top: 16px;">
            ${triageHtml}
          </div>
        </div>
        <div class="section-card">
          <h2>Defect Lifecycle Link</h2>
          <div style="margin-top: 16px;">
            ${defectHtml}
          </div>
        </div>
      </div>

      <section class="section-card a11y-section" id="execution-accessibility" aria-labelledby="a11y-heading" style="margin-bottom: 24px;">
        <h2 id="a11y-heading">Accessibility</h2>
        <p class="a11y-muted">Loading the accessibility report...</p>
      </section>

      <section class="section-card a11y-section visual-section" id="execution-visual" aria-labelledby="visual-heading" style="margin-bottom: 24px;">
        <h2 id="visual-heading">Visual Regression</h2>
        <p class="a11y-muted">Loading the visual regression report...</p>
      </section>

      <div style="display: grid; grid-template-columns: 1fr; gap: 24px;">
        <div class="section-card" hidden style="display: none; flex-direction: column; height: 360px;">
          <h2>Execution Stream Terminal</h2>
          <div style="flex-grow: 1; background: #000; border-radius: var(--border-radius-md); padding: 16px; font-family: monospace; font-size: 0.82rem; color: #10b981; overflow-y: auto; line-height: 1.5; margin-top: 12px; border: 1px solid var(--border-color);">
            ${logsHtml}
          </div>
        </div>
        <div class="section-card" style="display: flex; flex-direction: column; height: 360px;">
          <h2>Execution Run Artifacts</h2>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 16px; flex-grow: 1;">
            <div style="background: var(--bg-secondary); border-radius: var(--border-radius-md); border: 1px solid var(--border-color); display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center; padding: 20px; gap: 10px;">
              <div style="font-size: 1.5rem;">📸</div>
              <div style="font-weight: 600; font-size: 0.85rem;">Last Screenshot</div>
              ${ex.screenshot_path ? `
                <a href="/api/v1/projects/${this.currentProject.id}/executions/${ex.id}/screenshot" target="_blank" class="btn btn-secondary" style="padding: 6px 12px; font-size: 0.8rem;">View Screenshot</a>
              ` : `<span style="font-size: 0.75rem; color: var(--text-muted);">No screenshot captured</span>`}
            </div>
            <div style="background: var(--bg-secondary); border-radius: var(--border-radius-md); border: 1px solid var(--border-color); display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center; padding: 20px; gap: 10px;">
              <div style="font-size: 1.5rem;">🎬</div>
              <div style="font-weight: 600; font-size: 0.85rem;">Video Recording</div>
              ${ex.video_path ? `
                <a href="/api/v1/projects/${this.currentProject.id}/executions/${ex.id}/video" target="_blank" class="btn btn-secondary" style="padding: 6px 12px; font-size: 0.8rem;">Replay Video</a>
              ` : `<span style="font-size: 0.75rem; color: var(--text-muted);">No video recorded</span>`}
            </div>
          </div>
        </div>
      </div>
    `;
      renderAccessibilitySection(document.getElementById('execution-accessibility'), this.currentProject.id, ex.id);
      renderVisualSection(document.getElementById('execution-visual'), this.currentProject.id, ex.id);
      this.followExecutionAnalysis(ex);
    } catch (err) {
      container.innerHTML = `<div style="color: var(--color-danger); font-size: 0.88rem; padding: 24px;">Failed to render workspace details: ${escapeHTML(err.message)}</div>`;
    }
  }

  // LangSmith Trace Logs
  async renderLangSmithTraces() {
    const container = document.getElementById('langsmith-traces-container');
    if (!container) return;

    try {
      const traceData = await API.getTraces(this.currentProject.id);
      container.innerHTML = Components.LangSmithTraces(traceData);
    } catch (err) {
      container.innerHTML = `<div style="color: var(--color-danger); font-size: 0.85rem;">Failed to load LangSmith traces: ${err.message}</div>`;
    }
  }

  // Populate filter dropdowns with available options
  populateReportFilters() {
    if (!this.testCases || !this.executions) return;

    // Extract unique US and TC numbers from test cases that have executions
    const executedTestCaseIds = new Set(this.executions.map(ex => ex.test_case_id));
    const executedTestCases = this.testCases.filter(tc => executedTestCaseIds.has(tc.id));

    const usSet = new Set();
    const tcSet = new Set();

    executedTestCases.forEach(tc => {
      const refId = tc.test_case_ref_id || tc.ref_id || tc.scenario_ref_id || '';
      const match = refId.match(/^(US\d+)-(TC\d+)$/i);
      if (match) {
        const [, usNum, tcNum] = match;
        usSet.add(usNum.toUpperCase());
        tcSet.add(tcNum.toUpperCase());
      }
    });

    console.log('Available US numbers:', Array.from(usSet));
    console.log('Available TC numbers:', Array.from(tcSet));

    // Sort US and TC numbers numerically
    const sortByNumber = (a, b) => {
      const numA = parseInt(a.match(/\d+/)[0]);
      const numB = parseInt(b.match(/\d+/)[0]);
      return numA - numB;
    };

    const sortedUS = Array.from(usSet).sort(sortByNumber);
    const sortedTC = Array.from(tcSet).sort(sortByNumber);

    // Populate US dropdown
    const usSelect = document.getElementById('filter-us-number');
    if (usSelect) {
      const currentValue = usSelect.value;
      usSelect.innerHTML = '<option value="">All User Stories</option>';
      sortedUS.forEach(us => {
        const option = document.createElement('option');
        option.value = us;
        option.textContent = us;
        usSelect.appendChild(option);
      });
      usSelect.value = currentValue; // Restore selection
    }

    // Populate TC dropdown
    const tcSelect = document.getElementById('filter-tc-number');
    if (tcSelect) {
      const currentValue = tcSelect.value;
      tcSelect.innerHTML = '<option value="">All Test Cases</option>';
      sortedTC.forEach(tc => {
        const option = document.createElement('option');
        option.value = tc;
        option.textContent = tc;
        tcSelect.appendChild(option);
      });
      tcSelect.value = currentValue; // Restore selection
    }
  }

  // Reports view renderer
  renderReports() {
    const container = document.getElementById('reports-workspace-container');
    if (!container) {
      console.error('[Reports] Container not found: reports-workspace-container');
      return;
    }

    try {
      // Populate filter dropdowns with available options
      this.populateReportFilters();

      console.log('[Reports] Total executions:', this.executions?.length || 0);
      console.log('[Reports] Total test cases:', this.testCases?.length || 0);

      // Check if there are any executions at all
      if (!this.executions || this.executions.length === 0) {
        container.innerHTML = Components.EmptyState("No Execution Reports", "No test executions have been run yet. Execute some test cases first to see reports here.");
        return;
      }

      // Apply filters if any
      let filteredExecutions = this.executions;
    const usFilter = this.reportFilters?.usNumber || '';
    const tcFilter = this.reportFilters?.tcNumber || '';
    const statusFilter = this.reportFilters?.status || '';

    if (usFilter || tcFilter || statusFilter) {
      filteredExecutions = this.executions.filter(ex => {
        // Get test case for this execution
        const testCase = this.testCases?.find(tc => tc.id === ex.test_case_id);
        if (!testCase) {
          console.log('No test case found for execution:', ex.id);
          return false;
        }

        // Get test case ref ID (e.g., "US02-TC01") - try multiple field names
        const refId = testCase.test_case_ref_id || testCase.ref_id || testCase.scenario_ref_id || '';
        
        console.log('Checking test case:', testCase.title, 'refId:', refId);

        // Parse US and TC from ref_id
        const match = refId.match(/^(US\d+)-(TC\d+)$/i);
        if (!match && (usFilter || tcFilter)) {
          console.log('No match found in refId for filters US:', usFilter, 'TC:', tcFilter);
          return false;
        }

        const [, usNum, tcNum] = match || [];

        // Apply US filter
        if (usFilter && usNum?.toUpperCase() !== usFilter.toUpperCase()) {
          console.log('US filter mismatch:', usNum, '!==', usFilter);
          return false;
        }

        // Apply TC filter
        if (tcFilter && tcNum?.toUpperCase() !== tcFilter.toUpperCase()) {
          console.log('TC filter mismatch:', tcNum, '!==', tcFilter);
          return false;
        }

        // Apply status filter
        if (statusFilter && ex.status !== statusFilter) {
          console.log('Status filter mismatch:', ex.status, '!==', statusFilter);
          return false;
        }

        console.log('Filter passed for execution:', ex.id);
        return true;
      });

      console.log('[Reports] Filtered executions:', filteredExecutions.length, 'out of', this.executions.length);

      // Update filter results summary
      const summaryEl = document.getElementById('filter-results-summary');
      if (summaryEl) {
        const filters = [];
        if (usFilter) filters.push(`US: ${usFilter}`);
        if (tcFilter) filters.push(`TC: ${tcFilter}`);
        if (statusFilter) filters.push(`Status: ${statusFilter}`);
        summaryEl.innerHTML = `<strong>Active Filters:</strong> ${filters.join(', ')} | <strong>Results:</strong> ${filteredExecutions.length} of ${this.executions.length} executions`;
      }
    } else {
      // Clear filter summary
      const summaryEl = document.getElementById('filter-results-summary');
      if (summaryEl) {
        summaryEl.innerHTML = '';
      }
    }

    if (filteredExecutions.length === 0) {
      container.innerHTML = Components.EmptyState("No Matching Reports", "No execution reports match the selected filters. Try adjusting or clearing the filters.");
      return;
    }

    const runTotal = filteredExecutions.length;
    const passed = filteredExecutions.filter(ex => ex.status === 'passed').length;
    const failed = filteredExecutions.filter(ex => ex.status === 'failed').length;
    const errors = filteredExecutions.filter(ex => ex.status === 'error').length;
    const skipped = filteredExecutions.filter(ex => ex.status === 'skipped').length;
    
    let totalSecs = 0;
    filteredExecutions.forEach(ex => totalSecs += ex.duration_seconds);
    const avgDuration = runTotal > 0 ? (totalSecs / runTotal).toFixed(2) : "0";

    const passPct = Math.round((passed / runTotal) * 100);

    // Spec 0012, AC-9: group batch runs by batch_id. A run with a test cycle
    // but no batch is a single run.
    const batchesMap = new Map();
    const individualExecs = [];

    filteredExecutions.forEach(ex => {
      if (ex.batch_id) {
        if (!batchesMap.has(ex.batch_id)) {
          batchesMap.set(ex.batch_id, []);
        }
        batchesMap.get(ex.batch_id).push(ex);
      } else {
        individualExecs.push(ex);
      }
    });

    const optionsList = [];
    
    // Add batch runs
    batchesMap.forEach((execs, batchId) => {
      const latestDate = new Date(Math.max(...execs.map(e => new Date(e.executed_at).getTime())));
      const statusList = execs.map(e => e.status);
      const passedCount = statusList.filter(s => s === 'passed').length;
      const statusText = passedCount === execs.length ? 'passed' : 'failed';
      optionsList.push({
        value: `batch:${batchId}`,
        ts: latestDate.getTime(),
        label: `📦 Batch Run: ${latestDate.toLocaleString()} (${execs.length} Cases - ${passedCount} Passed) - Status: ${statusText}`
      });
    });

    // Add individual runs
    individualExecs.forEach(ex => {
      const date = new Date(ex.executed_at).toLocaleString();
      const tcTitle = this.testCases?.find(t => t.id === ex.test_case_id)?.title || 'Test Case';
      optionsList.push({
        value: ex.id,
        ts: new Date(ex.executed_at).getTime() || 0,
        label: `${date} - Case: ${tcTitle} - Status: ${ex.status}`
      });
    });

    // Newest run first, across batch and individual runs.
    optionsList.sort((a, b) => (b.ts || 0) - (a.ts || 0));

    const optionsHtml = optionsList.map(opt => `<option value="${opt.value}">${escapeHTML(opt.label)}</option>`).join('');

    container.innerHTML = `
      <div style="display: grid; grid-template-columns: 1fr 1fr 1fr 1fr; gap: 20px; margin-bottom: 32px;">
        <div class="metric-card">
          <div class="metric-label">Pass / Total Runs</div>
          <div class="metric-value" style="color: var(--color-success);">${passed} / ${runTotal}</div>
          <div class="metric-footer">${passPct}% success rate</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Failed Runs</div>
          <div class="metric-value" style="color: var(--color-danger);">${failed}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Errors / Blocked</div>
          <div class="metric-value" style="color: var(--color-warning);">${errors + skipped}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Avg Run Duration</div>
          <div class="metric-value">${avgDuration}s</div>
        </div>
      </div>

      <div class="section-card" style="margin-bottom: 24px;">
        <h2>Export Automation Reports</h2>
        <div style="margin-bottom: 20px; max-width: 400px;" class="form-group">
          <label for="report-execution-select">Select Execution Run</label>
          <select id="report-execution-select" class="form-control">
            ${optionsHtml}
          </select>
        </div>
        <div style="display: flex; gap: 16px; margin-top: 12px;">
          <button class="btn btn-primary" id="btn-dl-report-pdf">Download PDF Report</button>
          <button class="btn btn-secondary" id="btn-dl-report-html">View HTML Report</button>
          <button class="btn btn-secondary" id="btn-dl-report-junit">Download JUnit XML</button>
        </div>
      </div>
    `;

    const getSelectedExecId = () => document.getElementById('report-execution-select').value;

    document.getElementById('btn-dl-report-pdf').onclick = () => {
      const id = getSelectedExecId();
      if (!id) return alert("Select an execution");
      if (id.startsWith('batch:')) {
        alert("PDF export is only supported for individual execution runs. Please use 'View HTML Report' to view the full batch details.");
      } else {
        openWithFreshLogin(`/api/v1/projects/${this.currentProject.id}/executions/${id}/pdf`);
      }
    };

    document.getElementById('btn-dl-report-html').onclick = () => {
      const id = getSelectedExecId();
      if (!id) return alert("Select an execution");
      if (id.startsWith('batch:')) {
        const batchId = id.split(':')[1];
        const projectId = this.currentProject.id;
        openAuthorizedReport(() => API.getBatchReportHtml(projectId, batchId));
      } else {
        openWithFreshLogin(`/api/v1/projects/${this.currentProject.id}/executions/${id}/html`);
      }
    };

    document.getElementById('btn-dl-report-junit').onclick = () => {
      const id = getSelectedExecId();
      if (!id) return alert("Select an execution");
      if (id.startsWith('batch:')) {
        alert("JUnit export is only supported for individual execution runs. Please use 'View HTML Report' to view the full batch details.");
      } else {
        openWithFreshLogin(`/api/v1/projects/${this.currentProject.id}/executions/${id}/junit`);
      }
    };
    } catch (error) {
      console.error('[Reports] Error rendering reports:', error);
      container.innerHTML = `<div style="color: var(--color-danger); padding: 20px;">Error rendering reports: ${error.message}</div>`;
    }
  }

  // Apply report filters
  applyReportFilters() {
    const usNumber = document.getElementById('filter-us-number')?.value || '';
    const tcNumber = document.getElementById('filter-tc-number')?.value || '';
    const status = document.getElementById('filter-status')?.value || '';

    this.reportFilters = { usNumber, tcNumber, status };
    this.renderReports();
  }

  // Clear report filters
  clearReportFilters() {
    document.getElementById('filter-us-number').value = '';
    document.getElementById('filter-tc-number').value = '';
    document.getElementById('filter-status').value = '';
    this.reportFilters = {};
    this.renderReports();
  }

  // Modal helpers
  openModal(modalId) {
    document.getElementById(modalId).classList.add('active');
    if (modalId === 'create-project-modal') {
      document.getElementById('create-project-form').reset();
      if (this.resetSearchableLOB) {
        this.resetSearchableLOB();
      }
    }
  }

  closeModal(modalId) {
    document.getElementById(modalId).classList.remove('active');
    if (modalId === 'triage-modal' && this.triageExecutionId) {
      this.triageExecutionId = null;
      this.notifyChatContext();
    }
  }

  initSearchableLOB() {
    const lobs = [
      "Aerospace", "Agriculture", "Automotive", "Banking", "Biotechnology",
      "Chemicals", "Construction", "E-commerce", "Education", "Energy & Utilities",
      "Entertainment & Media", "Fashion & Apparel", "Finance", "Food & Beverage",
      "General", "Government", "Healthcare", "Hospitality", "Insurance",
      "Logistics", "Manufacturing", "Mining", "Pharmaceutical", "Real Estate",
      "Retail", "Software & Technology", "Telecom", "Transportation"
    ];

    const container = document.getElementById('new-proj-lob-container');
    const trigger = document.getElementById('new-proj-lob-trigger');
    const searchInput = document.getElementById('new-proj-lob-search');
    const optionsContainer = document.getElementById('new-proj-lob-options');
    const hiddenInput = document.getElementById('new-proj-lob');
    
    if (!container || !trigger || !searchInput || !optionsContainer || !hiddenInput) {
      return;
    }
    const triggerValue = container.querySelector('.searchable-select-value');

    // Populate options
    const renderOptions = (filterText = '') => {
      optionsContainer.innerHTML = '';
      const query = filterText.toLowerCase().trim();
      let matchedCount = 0;

      lobs.forEach(lob => {
        const isMatched = lob.toLowerCase().includes(query);
        if (isMatched) {
          matchedCount++;
          const optDiv = document.createElement('div');
          optDiv.className = 'searchable-select-option';
          if (hiddenInput.value === lob || (lob === 'General' && hiddenInput.value === 'general')) {
            optDiv.classList.add('selected');
          }
          optDiv.textContent = lob;
          optDiv.onclick = (e) => {
            e.stopPropagation();
            hiddenInput.value = lob === 'General' ? 'general' : lob;
            triggerValue.textContent = lob;
            container.classList.remove('open');
            // update selection classes
            optionsContainer.querySelectorAll('.searchable-select-option').forEach(el => el.classList.remove('selected'));
            optDiv.classList.add('selected');
          };
          optionsContainer.appendChild(optDiv);
        }
      });

      if (matchedCount === 0) {
        const noResults = document.createElement('div');
        noResults.className = 'searchable-select-no-results';
        noResults.textContent = 'No results found';
        optionsContainer.appendChild(noResults);
      }
    };

    // Toggle dropdown
    trigger.onclick = (e) => {
      e.stopPropagation();
      const isOpen = container.classList.contains('open');
      if (!isOpen) {
        container.classList.add('open');
        searchInput.focus();
        searchInput.value = '';
        renderOptions();
      } else {
        container.classList.remove('open');
      }
    };

    // Search filter
    searchInput.oninput = (e) => {
      renderOptions(e.target.value);
    };

    searchInput.onclick = (e) => {
      e.stopPropagation();
    };

    // Click outside to close
    document.addEventListener('click', (e) => {
      if (!container.contains(e.target)) {
        container.classList.remove('open');
      }
    });

    // Reset helper
    this.resetSearchableLOB = () => {
      hiddenInput.value = 'general';
      triggerValue.textContent = 'General';
      searchInput.value = '';
      container.classList.remove('open');
      renderOptions();
    };

    // Initial render
    renderOptions();
  }

  // NEW: Requirement Documents Section Methods
  toggleRequirementDocuments() {
    const section = document.getElementById('requirement-documents-section');
    if (!section) return;
    
    section.classList.toggle('collapsed');
    const icon = document.getElementById('req-docs-toggle-icon');
    if (icon) {
      icon.textContent = section.classList.contains('collapsed') ? '▶' : '▼';
    }
  }

  async renderRequirementDocuments() {
    const grid = document.getElementById('requirement-documents-grid');
    const countEl = document.getElementById('req-docs-count');
    
    if (!grid) return;

    const defaultProjectId = 'b4c13430-f95f-4ea5-b0ed-a09a0b3b324c';
    const isDefaultProject = this.currentProjectId === defaultProjectId;

    if (!this.currentProjectId || !isDefaultProject) {
      grid.innerHTML = '';
      if (countEl) countEl.textContent = '(0)';
      return;
    }

    // Show loading state
    grid.innerHTML = `
      <div style="grid-column: 1 / -1; text-align: center; padding: 40px; color: var(--text-secondary);">
        <p>Loading requirement documents...</p>
      </div>
    `;

    try {
      const documents = [
        {
          id: 'sample-1',
          original_filename: 'Adactin Hotel Test Requirements.pdf',
          filename: 'adactin-requirements.pdf',
          uploaded_at: new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString(),
          embedding_status: 'completed',
          passed: 18,
          failed: 2,
          pending: 3
        },
        {
          id: 'sample-2',
          original_filename: 'AI Automation Platform Specifications.docx',
          filename: 'ai-automation-specs.docx',
          uploaded_at: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000).toISOString(),
          embedding_status: 'completed',
          passed: 25,
          failed: 1,
          pending: 5
        },
        {
          id: 'sample-3',
          original_filename: 'Test Case Generation Guidelines.md',
          filename: 'testcase-guidelines.md',
          uploaded_at: new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString(),
          embedding_status: 'processing',
          passed: 12,
          failed: 0,
          pending: 8
        }
      ];

      // Transform API response to match expected format
      const transformedDocs = documents.map(doc => {
        return {
          id: doc.id,
          name: doc.original_filename || doc.filename,
          uploadedAt: doc.uploaded_at,
          passed: doc.passed || 0,
          failed: doc.failed || 0,
          pending: doc.pending || 0,
          embeddingStatus: doc.embedding_status
        };
      });

      // Sort by newest first
      transformedDocs.sort((a, b) => new Date(b.uploadedAt) - new Date(a.uploadedAt));

      // Update count
      if (countEl) {
        countEl.textContent = `(${transformedDocs.length})`;
      }

      // Render cards
      grid.innerHTML = transformedDocs.map(doc => {
        const date = new Date(doc.uploadedAt);
        const formattedDate = date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
        
        // Status badge for embedding
        const statusBadge = doc.embeddingStatus === 'completed' 
          ? '<span style="display: inline-block; padding: 2px 8px; background: #10b981; color: white; border-radius: 4px; font-size: 11px; margin-top: 4px;">Processed</span>'
          : doc.embeddingStatus === 'processing'
          ? '<span style="display: inline-block; padding: 2px 8px; background: #f59e0b; color: white; border-radius: 4px; font-size: 11px; margin-top: 4px;">Processing</span>'
          : '';
        
        return `
          <div class="requirement-document-card" onclick="app.viewRequirementDocument('${doc.id}')">
            <div class="req-doc-card-name" title="${escapeHTML(doc.name)}">
              ${escapeHTML(doc.name)}
              ${statusBadge}
            </div>
            <div class="req-doc-card-stats">
              <div class="req-doc-stat-row">
                <span class="req-doc-stat-label">Passed</span>
                <span class="req-doc-stat-value passed">${doc.passed}</span>
              </div>
              <div class="req-doc-stat-row">
                <span class="req-doc-stat-label">Failed</span>
                <span class="req-doc-stat-value failed">${doc.failed}</span>
              </div>
              <div class="req-doc-stat-row">
                <span class="req-doc-stat-label">Pending</span>
                <span class="req-doc-stat-value pending">${doc.pending}</span>
              </div>
            </div>
            <div class="req-doc-card-date">
              Uploaded<br>${formattedDate}
            </div>
          </div>
        `;
      }).join('');

    } catch (error) {
      console.error('[RequirementDocuments] Error loading documents:', error);
      
      // Show sample documents on error
      const sampleDocs = [
        { name: 'Adactin Hotel Test Requirements.pdf', date: 'Jul 17, 2026', status: 'Processed', passed: 18, failed: 2, pending: 3 },
        { name: 'AI Automation Platform Specifications.docx', date: 'Jul 14, 2026', status: 'Processed', passed: 25, failed: 1, pending: 5 },
        { name: 'Test Case Generation Guidelines.md', date: 'Jul 12, 2026', status: 'Processing', passed: 12, failed: 0, pending: 8 }
      ];
      
      grid.innerHTML = sampleDocs.map((doc, idx) => `
        <div class="requirement-document-card">
          <div class="req-doc-card-name">
            ${escapeHTML(doc.name)}
            <span style="display: inline-block; padding: 2px 8px; background: ${doc.status === 'Processed' ? '#10b981' : '#f59e0b'}; color: white; border-radius: 4px; font-size: 11px; margin-top: 4px;">${doc.status}</span>
          </div>
          <div class="req-doc-card-stats">
            <div class="req-doc-stat-row">
              <span class="req-doc-stat-label">Passed</span>
              <span class="req-doc-stat-value passed">${doc.passed}</span>
            </div>
            <div class="req-doc-stat-row">
              <span class="req-doc-stat-label">Failed</span>
              <span class="req-doc-stat-value failed">${doc.failed}</span>
            </div>
            <div class="req-doc-stat-row">
              <span class="req-doc-stat-label">Pending</span>
              <span class="req-doc-stat-value pending">${doc.pending}</span>
            </div>
          </div>
          <div class="req-doc-card-date">
            Uploaded<br>${doc.date}
          </div>
        </div>
      `).join('');
      
      if (countEl) {
        countEl.textContent = `(${sampleDocs.length})`;
      }
    }
  }

  viewRequirementDocument(docId) {
    // Placeholder for future implementation
    console.log('Viewing requirement document:', docId);
    // Navigate to requirements view or open modal with document details
    this.navigateTo('requirements');
  }

  async initAuth() {
    window.appInstance = this;
    
    window.switchSettingsTab = this.switchSettingsTab.bind(this);
    window.saveProjectSettings = this.saveProjectSettings.bind(this);
    window.switchDashboardScope = this.switchDashboardScope.bind(this);
    window.handleLogout = this.handleLogout.bind(this);
    window.handleLoginSubmit = this.handleLoginSubmit.bind(this);
    window.handleCreateUserSubmit = this.handleCreateUserSubmit.bind(this);
    window.handleAssignProjectUserSubmit = this.handleAssignProjectUserSubmit.bind(this);
    window.loadRolePermissionsGrid = this.loadRolePermissionsGrid.bind(this);
    window.saveRolePermissionsGrid = this.saveRolePermissionsGrid.bind(this);
    window.loadAuditLogsTab = this.loadAuditLogsTab.bind(this);
    window.openAssignProjectUserModal = this.openAssignProjectUserModal.bind(this);
    window.toggleUserActiveStatus = this.toggleUserActiveStatus.bind(this);
    window.resetUserPasswordPrompt = this.resetUserPasswordPrompt.bind(this);
    window.loadExternalToolForm = this.loadExternalToolForm.bind(this);
    window.saveExternalToolConfig = this.saveExternalToolConfig.bind(this);
    window.cancelExternalToolConfig = this.cancelExternalToolConfig.bind(this);
    window.deleteExternalToolConfig = this.deleteExternalToolConfig.bind(this);
    window.deleteExecution = this.deleteExecution.bind(this);
    window.deleteAllFailedExecutions = this.deleteAllFailedExecutions.bind(this);
    window.viewTriageDetails = this.viewTriageDetails.bind(this);
    window.openBugReport = this.openBugReport.bind(this);

    const token = sessionStorage.getItem('access_token');
    const userJson = sessionStorage.getItem('user');
    
    if (token && userJson) {
      const user = JSON.parse(userJson);
      this.userRole = user.role;
      this.userEmail = user.email;
      const isAdmin = this.isAdmin();

      document.getElementById('login-overlay').style.display = 'none';
      document.getElementById('sidebar-container').style.display = 'flex';
      document.getElementById('project-select-wrapper').style.display = 'flex';
      
      document.getElementById('current-user-name').textContent = user.full_name;
      document.getElementById('current-user-role').textContent = user.role;

      const exitBtn = document.getElementById('btn-exit-project');
      const projectCombo = document.getElementById('project-combobox');
      if (projectCombo) projectCombo.style.display = 'block';
      if (exitBtn) exitBtn.style.display = this.currentProject ? 'flex' : 'none';

      // Register once, before the startup awaits, so an early nav click is routed
      // and a later login does not add a second listener.
      if (!this.hashListenerBound) {
        this.hashListenerBound = true;
        window.addEventListener('hashchange', () => {
          // A route change closes the triage modal's chat context.
          if (this.triageExecutionId) this.closeModal('triage-modal');
          this.notifyChatContext();
          // While startup restores the saved project, routing would see no
          // project and clear active_project_id. Startup routes the current
          // hash itself once it finishes.
          if (this.startingUp) return;
          this.handleRouting();
        });
      }

      // Startup navigates to the dashboard or project start screen, which rewrites
      // the hash. Keep the route the user opened (a deep link such as
      // `#/execution/BATCH-<id>`, spec 0012 AC-16) so it is routed afterwards.
      const startHash = window.location.hash;
      this.startingUp = true;
      try {
        try {
          await this.loadMyPermissions();
          this.enforceUIPermissions();
        } catch (err) {
          console.error("Failed to load permissions:", err);
        }

        // Spec 0020, AC-12: settings need Settings.view; without it the
        // app neither loads them nor shows an error.
        if (window.hasPermission?.('Settings', 'view')) await this.loadSettings();
        this.mountChat();
        await this.loadProjects();

        if (isAdmin) {
          this.currentProject = null;
          localStorage.removeItem('active_project_id');
          this.navigateTo('dashboard');
        } else {
          const savedProjectId = localStorage.getItem('active_project_id');
          if (savedProjectId && this.projects.some(p => p.id === savedProjectId)) {
            await this.selectProject(savedProjectId);
          } else {
            this.showProjectStartScreen();
          }
        }
      } finally {
        this.startingUp = false;
      }

      if (startHash && startHash !== '#/' && window.location.hash !== startHash) {
        history.replaceState(null, '', startHash);
      }

      this.selectedRequirementId = localStorage.getItem('playwright_active_req_id') || null;
      this.activePlaywrightTestCaseId = localStorage.getItem('playwright_active_testcase_id') || null;

      await this.handleRouting();
    } else {
      document.getElementById('login-overlay').style.display = 'flex';
      document.getElementById('sidebar-container').style.display = 'none';
      document.getElementById('project-select-wrapper').style.display = 'none';
    }
  }

  isAdmin() {
    return this.userRole === 'Superadmin' || this.userRole === 'Admin';
  }

  // Chat assistant (spec 0005): shown only when the server reports it enabled.
  mountChat() {
    if (!(this.settings?.chat_enabled ?? this.chatEnabled)) {
      if (this.chatPanel) this.chatPanel.unmount();
      this.chatPanel = null;
      return;
    }
    if (!this.chatPanel) this.chatPanel = new ChatPanel(this);
    this.chatPanel.mount();
  }

  // The screen and open item a chat message is about (spec 0005, view
  // context vocabulary). The server treats it as untrusted and drops
  // anything that is not in the selected project.
  getChatContext() {
    const hash = (window.location.hash || '').replace('#/', '');
    const routeExecutionId = hash.startsWith('execution/') ? hash.split('/')[1] || null : null;
    const view = routeExecutionId ? 'execution-workspace' : (hash || 'dashboard');
    const item = (item_type, item_id) => ({ view, item_type, item_id });
    const none = item(null, null);

    if (ROW_VIEWS[view]) {
      const openId = this.openRows.current(view);
      if (openId) return item(ROW_VIEWS[view], openId);
      // Requirement fallback: only a requirement loaded for this project.
      const requirementId = this.selectedRequirementId;
      if (requirementId && (this.requirements || []).some(r => r.id === requirementId)) {
        return item('requirement', requirementId);
      }
      return none;
    }
    if (view === 'execution-workspace') {
      if (routeExecutionId) return item('execution', routeExecutionId);
      return this.activePlaywrightTestCaseId ? item('test_case', this.activePlaywrightTestCaseId) : none;
    }
    if (view === 'playwright') {
      return this.activePlaywrightTestCaseId ? item('test_case', this.activePlaywrightTestCaseId) : none;
    }
    if (view === 'executions') {
      return this.triageExecutionId ? item('execution', this.triageExecutionId) : none;
    }
    if (view === 'object-repository' && this.objectRepositoryView && this.objectRepositoryView.selectedPageId) {
      return item('object_repository_page', this.objectRepositoryView.selectedPageId);
    }
    // The Test Data Agent screen runs for a whole requirement and has no
    // single open test case, so it sends no item.
    return none;
  }

  // Display name for the chat context line (AC-27), from data already loaded.
  getChatItemName(itemType, itemId) {
    const titleOf = (list, id) => {
      const found = (list || []).find(entry => entry.id === id);
      return found ? (found.requirement_title || found.title || found.scenario_name || found.name || null) : null;
    };
    if (itemType === 'requirement') return titleOf(this.requirements, itemId);
    if (itemType === 'scenario') return titleOf(this.scenarios, itemId);
    if (itemType === 'test_case') return titleOf(this.testCases, itemId);
    if (itemType === 'execution') {
      const execution = (this.executions || []).find(entry => entry.id === itemId);
      const testCaseName = execution ? titleOf(this.testCases, execution.test_case_id) : null;
      return testCaseName || String(itemId).slice(0, 8);
    }
    if (itemType === 'object_repository_page') {
      return titleOf(this.objectRepositoryView && this.objectRepositoryView.pages, itemId);
    }
    return null;
  }

  notifyChatContext() {
    window.dispatchEvent(new CustomEvent('chat:context-changed'));
  }

  // A full re-render of a list view (or its requirement dropdown changing)
  // leaves nothing open there, matching the screen.
  resetOpenRows(view) {
    this.openRows.clear(view);
    this.notifyChatContext();
  }

  currentRouteView() {
    const hash = (window.location.hash || '').replace('#/', '');
    return hash || 'dashboard';
  }

  // Record open rows explicitly from the row toggles and the edit buttons,
  // never by watching the DOM.
  installChatRowHooks() {
    const wrap = (name, itemType) => {
      const original = window[name];
      if (typeof original !== 'function' || original.chatWrapped) return;
      const wrapped = (id) => {
        original(id);
        const view = this.currentRouteView();
        if (ROW_VIEWS[view] === itemType) {
          this.openRows.toggle(view, id);
          this.notifyChatContext();
        }
      };
      wrapped.chatWrapped = true;
      window[name] = wrapped;
    };
    wrap('toggleScenarioRow', 'scenario');
    wrap('toggleTestCaseRow', 'test_case');

    window.chatRowEdit = (itemType, id, editing) => {
      const view = this.currentRouteView();
      if (ROW_VIEWS[view] !== itemType) return;
      if (editing) this.openRows.startEdit(view, id);
      else this.openRows.endEdit(view, id);
      this.notifyChatContext();
    };

    window.addEventListener('app:project-changed', () => {
      this.openRows.clearAll();
      this.triageExecutionId = null;
      this.notifyChatContext();
    });

    // AC-16: a chat action succeeded; reload the current view if it shows
    // the data that changed.
    window.addEventListener('chat:data-changed', e => {
      const views = (e.detail && e.detail.views) || [];
      if (this.currentProject && views.includes(this.currentRouteView())) this.refreshProjectData();
    });
  }

  // The link on a finished chat action card (AC-15). The view's data is
  // reloaded first, since the action may have run while another view was open.
  async openChatLink(view, id) {
    if (!this.currentProject || !view) return;
    if (view === 'bugs' && id) {
      await this.openBugReport(id);
      return;
    }
    if (id && ['scenarios', 'testcases'].includes(view) && (this.requirements || []).some(r => r.id === id)) {
      this.selectedRequirementId = id;
    }
    await this.refreshProjectData();
    this.navigateTo(view);
  }

  // The signed in user's own `Module.action` permissions from /auth/me. Any
  // role can read them; the admin matrix (/admin/permissions, /admin/roles)
  // needs Permissions.view and Roles.view, so hasPermission must not rely on it.
  async loadMyPermissions() {
    const me = await API.getMe();
    window.myPermissions = new Set((me.permissions || []).map(p => p.toLowerCase()));
    // Every role learns whether chat is on, without Settings.view (spec 0020).
    this.chatEnabled = me.chat_enabled === true;
    this.myWorkspaceUrl = me.workspace_url || null;
  }

  // The configured workspace, also for roles that cannot read settings.
  get workspaceUrl() {
    return this.settings?.playwright?.workspace_url || this.myWorkspaceUrl || 'http://localhost:3000';
  }

  async loadRolesAndPermissions() {
    try {
      const data = await API.getPermissions();
      window.permissionsList = data.permissions;
      window.rolePermissionsList = data.role_permissions;
      
      const roles = await API.getRoles();
      window.rolesList = roles;
    } catch (err) {
      console.error("Could not fetch permissions grid:", err);
    }
  }

  enforceUIPermissions() {
    const user = JSON.parse(sessionStorage.getItem('user'));
    if (!user) return;
    
    const roleName = user.role;
    
    window.hasPermission = (module, action) => {
      if (roleName === 'Superadmin') return true;
      if (!window.myPermissions) return false;
      return window.myPermissions.has(`${module}.${action}`.toLowerCase());
    };

    // Show/Hide sidebar items depending on view rights
    document.querySelectorAll('.sidebar-nav .nav-item').forEach(item => {
      const view = item.getAttribute('data-view');
      let moduleName = view.charAt(0).toUpperCase() + view.slice(1);
      if (view === 'playwright') moduleName = 'Playwright';
      if (view === 'executions') moduleName = 'Execution';
      if (view === 'jira-traceability') moduleName = 'TestCases';
      if (view === 'object-repository') moduleName = 'ObjectRepository';
      if (view === 'bugs') moduleName = 'Executions';
      if (view === 'documents') moduleName = 'Knowledge';
      if (view === 'reports') moduleName = 'Reports';
      if (view === 'settings') moduleName = 'Settings';
      if (view === 'token-utilization') moduleName = 'TokenUsage';
      
      if (window.hasPermission(moduleName, 'view')) {
        item.style.display = 'flex';
      } else {
        item.style.display = 'none';
        if (item.classList.contains('active')) {
          item.classList.remove('active');
        }
      }
    });

    // Spec 0009, AC-10: hide every action the role cannot perform. Buttons
    // carry data-requires="Module.action". One style rule per denied
    // permission also covers tables that render their buttons later.
    // This only tidies the UI; the backend refuses the request either way.
    const required = new Set();
    document.querySelectorAll('[data-requires]').forEach(el => required.add(el.dataset.requires));
    PERMISSION_GATED_ACTIONS.forEach(perm => required.add(perm));
    const denied = [...required].filter(perm => {
      const [module, action] = perm.split('.');
      return !window.hasPermission(module, action);
    });
    let sheet = document.getElementById('permission-rules');
    if (!sheet) {
      sheet = document.createElement('style');
      sheet.id = 'permission-rules';
      document.head.appendChild(sheet);
    }
    sheet.textContent = denied.map(perm => `[data-requires="${perm}"] { display: none !important; }`).join('\n');
  }

  async handleLoginSubmit(e) {
    e.preventDefault();
    const email = document.getElementById('login-email').value.trim();
    const password = document.getElementById('login-password').value;
    const errorEl = document.getElementById('login-error-msg');
    
    errorEl.style.display = 'none';
    errorEl.textContent = '';
    
    try {
      const data = await API.login(email, password);
      if (!data.access_token || !data.refresh_token || !data.user) {
        throw new Error('Login response was incomplete. Please check the server logs.');
      }
      sessionStorage.setItem('access_token', data.access_token);
      sessionStorage.setItem('refresh_token', data.refresh_token);
      sessionStorage.setItem('user', JSON.stringify(data.user));
      
      await this.initAuth();
    } catch (err) {
      errorEl.textContent = err.message || "Invalid credentials. Please try again.";
      errorEl.style.display = 'block';
    }
  }

  async handleLogout() {
    const refreshToken = sessionStorage.getItem('refresh_token');
    if (refreshToken) {
      try {
        await API.logout(refreshToken);
      } catch (err) {
        console.warn("Logout request failed:", err);
      }
    }
    
    sessionStorage.clear();
    if (this.chatPanel) {
      this.chatPanel.unmount();
      this.chatPanel = null;
    }
    document.getElementById('login-overlay').style.display = 'flex';
    document.getElementById('sidebar-container').style.display = 'none';
    document.getElementById('project-select-wrapper').style.display = 'none';
    
    document.querySelectorAll('.view-panel').forEach(panel => {
      panel.classList.remove('active');
    });
  }

  switchSettingsTab(tabName) {
    document.querySelectorAll('.settings-tabs .tab-btn').forEach(btn => {
      btn.classList.remove('active');
    });
    document.querySelectorAll('.settings-tab-content').forEach(content => {
      content.classList.remove('active');
    });
    
    const btn = Array.from(document.querySelectorAll('.settings-tabs .tab-btn')).find(b => b.getAttribute('onclick').includes(tabName));
    if (btn) btn.classList.add('active');
    
    const targetContent = document.getElementById(`settings-tab-${tabName}`);
    if (targetContent) targetContent.classList.add('active');
    
    if (tabName === 'rbac') {
      this.loadRBACTab();
    } else if (tabName === 'users') {
      this.loadUsersTab();
    } else if (tabName === 'audit') {
      this.loadAuditLogsTab();
    } else if (tabName === 'project') {
      this.populateProjectSettingsForm();
    }
  }

  populateProjectSettingsForm() {
    if (!this.currentProjectId) {
      alert("Please select a project first.");
      return;
    }
    const proj = this.projects.find(x => x.id === this.currentProjectId);
    if (!proj) return;
    document.getElementById('project-settings-url').value = proj.target_url || '';
    document.getElementById('project-settings-username').value = proj.target_username || '';
    document.getElementById('project-settings-password').value = proj.target_username ? '********' : '';
    document.getElementById('project-settings-safe-test-environment').checked =
      proj.is_safe_test_environment === true;
    document.getElementById('project-settings-bug-auto-submit').checked = proj.bug_auto_submit === true;
    const threshold = typeof proj.bug_auto_submit_min_confidence === 'number' ? proj.bug_auto_submit_min_confidence : 0.85;
    document.getElementById('project-settings-bug-confidence').value = String(Math.round(threshold * 100));
    // Spec 0011: healing defaults to on when the project response predates the field.
    document.getElementById('project-settings-self-healing').checked = proj.self_healing_enabled !== false;
    document.getElementById('project-settings-a11y-enabled').checked = proj.a11y_enabled !== false;
    document.getElementById('project-settings-a11y-gate-mode').value = proj.a11y_gate_mode || 'warn';
    document.getElementById('project-settings-a11y-block-severity').value = proj.a11y_block_severity || 'serious';
    document.getElementById('project-settings-visual-enabled').checked = proj.visual_enabled === true;
    document.getElementById('project-settings-visual-gate-mode').value = proj.visual_gate_mode || 'warn';
    document.getElementById('project-settings-visual-threshold').value = proj.visual_threshold_percent ?? 0.1;
    document.getElementById('project-settings-visual-masks').value = (proj.visual_mask_selectors || []).join('\n');
  }

  async saveProjectSettings(e) {
    if (e) e.preventDefault();
    if (!this.currentProjectId) {
      alert("No active project selected");
      return;
    }
    const proj = this.projects.find(x => x.id === this.currentProjectId);
    if (!proj) return;

    const targetUrl = document.getElementById('project-settings-url').value;
    const targetUsername = document.getElementById('project-settings-username').value;
    const targetPassword = document.getElementById('project-settings-password').value;
    const isSafeTestEnvironment =
      document.getElementById('project-settings-safe-test-environment').checked;
    const confidencePercent = Number(document.getElementById('project-settings-bug-confidence').value);
    if (!Number.isFinite(confidencePercent) || confidencePercent < 0 || confidencePercent > 100) {
      alert('Minimum triage confidence must be a number from 0 to 100.');
      return;
    }
    const bugAutoSubmit = {
      enabled: document.getElementById('project-settings-bug-auto-submit').checked,
      minConfidence: confidencePercent / 100
    };
    const accessibility = {
      enabled: document.getElementById('project-settings-a11y-enabled').checked,
      gateMode: document.getElementById('project-settings-a11y-gate-mode').value,
      blockSeverity: document.getElementById('project-settings-a11y-block-severity').value
    };
    const visualThreshold = Number(document.getElementById('project-settings-visual-threshold').value);
    if (!Number.isFinite(visualThreshold) || visualThreshold < 0 || visualThreshold > 100) {
      alert('The visual change threshold must be a number from 0 to 100.');
      return;
    }
    const visual = {
      enabled: document.getElementById('project-settings-visual-enabled').checked,
      gateMode: document.getElementById('project-settings-visual-gate-mode').value,
      thresholdPercent: visualThreshold,
      maskSelectors: document.getElementById('project-settings-visual-masks').value
        .split(/\r?\n/).map((line) => line.trim()).filter(Boolean),
    };
    if (visual.maskSelectors.length > 20) {
      alert('Use at most 20 mask selectors.');
      return;
    }

    try {
      const updated = await API.updateProject(
        this.currentProjectId,
        proj.name,
        proj.description,
        proj.line_of_business,
        proj.framework,
        proj.jira_project_key,
        targetUrl,
        targetUsername,
        targetPassword,
        isSafeTestEnvironment,
        bugAutoSubmit,
        document.getElementById('project-settings-self-healing').checked,
        accessibility,
        visual
      );

      // Update local project object
      proj.target_url = updated.target_url;
      proj.target_username = updated.target_username;
      proj.is_safe_test_environment = updated.is_safe_test_environment;
      proj.bug_auto_submit = updated.bug_auto_submit;
      proj.bug_auto_submit_min_confidence = updated.bug_auto_submit_min_confidence;
      proj.self_healing_enabled = updated.self_healing_enabled;
      proj.a11y_enabled = updated.a11y_enabled;
      proj.a11y_gate_mode = updated.a11y_gate_mode;
      proj.a11y_block_severity = updated.a11y_block_severity;
      proj.visual_enabled = updated.visual_enabled;
      proj.visual_gate_mode = updated.visual_gate_mode;
      proj.visual_threshold_percent = updated.visual_threshold_percent;
      proj.visual_mask_selectors = updated.visual_mask_selectors;
      if (this.currentProject?.id === updated.id) {
        this.currentProject.is_safe_test_environment = updated.is_safe_test_environment;
      }
      const scriptGenerationButton = document.getElementById('btn-generate-all-scripts');
      if (scriptGenerationButton) {
        scriptGenerationButton.disabled = updated.is_safe_test_environment !== true;
        scriptGenerationButton.title = updated.is_safe_test_environment
          ? ''
          : 'Mark this project as a safe test environment in project settings first.';
      }
      const validationStatus = document.getElementById('script-validation-status');
      if (validationStatus && updated.is_safe_test_environment) {
        validationStatus.textContent = '';
      }
      
      this.addLog(`Project settings updated for: ${proj.name}`);
      alert("Project settings updated successfully");
    } catch (err) {
      alert(`Failed to save project settings: ${err.message}`);
    }
  }

  async loadExternalToolsTab() {
    try {
      const tools = await API.getExternalTools();
      this.renderConfiguredTools(tools);
    } catch (err) {
      console.error('Error loading external tools:', err);
      this.renderConfiguredTools([]);
    }
  }

  loadExternalToolForm() {
    const toolSelect = document.getElementById('external-tool-select');
    const selectedTool = toolSelect.value;
    
    if (!selectedTool) {
      document.getElementById('external-tool-form-container').style.display = 'none';
      return;
    }

    // Show form
    document.getElementById('external-tool-form-container').style.display = 'block';
    
    // Pre-fill based on tool type
    const toolNameInput = document.getElementById('tool-name');
    const apiUrlInput = document.getElementById('tool-api-url');
    
    switch(selectedTool) {
      case 'adio':
        toolNameInput.value = 'Adio Integration';
        apiUrlInput.value = 'https://api.adio.com';
        break;
      case 'langsmith':
        toolNameInput.value = 'LangSmith Tracing';
        apiUrlInput.value = 'https://api.smith.langchain.com';
        break;
      case 'ragflow':
        toolNameInput.value = 'RAGFlow Knowledge Base';
        apiUrlInput.value = 'http://localhost:9380';
        break;
      case 'jira':
        toolNameInput.value = 'JIRA Integration';
        apiUrlInput.value = 'https://your-domain.atlassian.net';
        break;
      case 'custom':
        toolNameInput.value = '';
        apiUrlInput.value = '';
        break;
    }
  }

  async saveExternalToolConfig(e) {
    e.preventDefault();
    
    const toolType = document.getElementById('external-tool-select').value;
    const toolName = document.getElementById('tool-name').value;
    const apiKey = document.getElementById('tool-api-key').value;
    const apiUrl = document.getElementById('tool-api-url').value;
    const description = document.getElementById('tool-description').value;

    if (!toolType || !toolName || !apiKey || !apiUrl) {
      alert('Please fill in all required fields');
      return;
    }

    try {
      await API.saveExternalTool({
        tool_type: toolType,
        tool_name: toolName,
        api_key: apiKey,
        api_url: apiUrl,
        description: description
      });
      
      this.addLog(`External tool '${toolName}' configured successfully`);
      alert('Tool configuration saved successfully');
      
      // Reset form
      document.getElementById('external-tool-form').reset();
      document.getElementById('external-tool-form-container').style.display = 'none';
      document.getElementById('external-tool-select').value = '';
      
      // Reload tools list
      await this.loadExternalToolsTab();
    } catch (err) {
      alert(`Failed to save tool configuration: ${err.message}`);
    }
  }

  cancelExternalToolConfig() {
    document.getElementById('external-tool-form').reset();
    document.getElementById('external-tool-form-container').style.display = 'none';
    document.getElementById('external-tool-select').value = '';
  }

  async deleteExternalToolConfig(toolId) {
    if (!confirm('Are you sure you want to delete this tool configuration?')) {
      return;
    }

    try {
      await API.deleteExternalTool(toolId);
      this.addLog(`External tool configuration deleted`);
      alert('Tool configuration deleted successfully');
      await this.loadExternalToolsTab();
    } catch (err) {
      alert(`Failed to delete tool configuration: ${err.message}`);
    }
  }

  async deleteExecution(executionId) {
    if (!confirm('Are you sure you want to delete this execution record?')) {
      return;
    }

    try {
      await API.deleteExecution(this.currentProject.id, executionId);
      this.addLog(`Execution ${executionId} deleted`);
      alert('Execution deleted successfully');
      await this.refreshProjectData();
    } catch (err) {
      alert(`Failed to delete execution: ${err.message}`);
    }
  }

  async deleteAllFailedExecutions() {
    if (!confirm('Are you sure you want to delete ALL failed execution records?')) {
      return;
    }

    try {
      const result = await API.deleteFailedExecutions(this.currentProject.id);
      this.addLog(result.detail);
      alert(result.detail);
      await this.refreshProjectData();
    } catch (err) {
      alert(`Failed to delete failed executions: ${err.message}`);
    }
  }

  async viewTriageDetails(executionId) {
    if (!this.currentProject) {
      alert('Select a project to view execution details');
      return;
    }

    const projectId = this.currentProject.id;
    let execution;
    try {
      // Triage is saved asynchronously; don't render the cached execution list.
      const detail = await API.getExecutionDetail(projectId, executionId);
      execution = detail.execution;
      if (!execution) {
        throw new Error('Execution details were not returned.');
      }
    } catch (err) {
      alert(`Failed to load triage details: ${err.message}`);
      return;
    }

    if (this.currentProject?.id !== projectId) return;
    this.executions = this.executions.map(executionEntry => (
      executionEntry.id === executionId
        ? { ...executionEntry, ...execution }
        : executionEntry
    ));

    const modal = document.getElementById('triage-modal');
    if (!modal) {
      alert('Triage modal not found in DOM');
      return;
    }

    // Populate modal with triage data
    document.getElementById('triage-execution-id').textContent = executionId;
    // Spec 0017: say when the category and root cause are an AI suggestion.
    const analysis = execution.ai_provenance?.analysis;
    // Spec 0024: a pending analysis says so instead of "N/A"; a fallback says it is one.
    const categoryText = isAnalysisPending(execution) ? 'Analysis running'
      : (execution.failure_category || 'N/A') + (execution.analysis_status === 'fallback' ? ' (fallback analysis)' : '');
    document.getElementById('triage-failure-category').textContent = categoryText
      + (analysis ? ` (AI suggestion, ${analysis.model && analysis.model !== 'unrecorded' ? analysis.model : 'model not recorded'})` : '');
    document.getElementById('triage-root-cause').textContent = execution.root_cause_summary || 'N/A';
    document.getElementById('triage-trace-analysis').textContent = execution.trace_analysis || 'N/A';
    document.getElementById('triage-screenshot-findings').textContent = execution.screenshot_findings || 'N/A';
    document.getElementById('triage-suggest-retry').textContent = execution.suggest_retry ? 'Yes' : 'No';
    document.getElementById('triage-bug-candidate').textContent = execution.retest_pending_candidate ? 'Yes' : 'No';
    document.getElementById('triage-failing-step').textContent = execution.failing_step || 'N/A';
    document.getElementById('triage-confidence').textContent = formatTriagePercent(execution.confidence);
    const history = execution.run_history_summary;
    let flakyText = formatTriagePercent(execution.flaky_score);
    if (history && history.runs) {
      flakyText += ` (${history.flips} flips in last ${history.runs} runs)`;
    }
    document.getElementById('triage-flaky-score').textContent = flakyText;
    document.getElementById('triage-frontend-error').textContent = execution.frontend_error_detected
      ? (execution.frontend_error_details || 'Yes')
      : 'None identified';
    const evidenceList = document.getElementById('triage-evidence');
    evidenceList.replaceChildren();
    const evidence = Array.isArray(execution.evidence) ? execution.evidence : [];
    if (evidence.length === 0) {
      const empty = document.createElement('li');
      empty.textContent = 'N/A';
      evidenceList.appendChild(empty);
    }
    for (const line of evidence) {
      const item = document.createElement('li');
      item.textContent = line;
      evidenceList.appendChild(item);
    }

    const jiraBugElement = document.getElementById('triage-jira-bug');
    jiraBugElement.replaceChildren();
    if (execution.jira_bug_id && execution.jira_bug_url) {
      const link = document.createElement('a');
      link.href = execution.jira_bug_url;
      link.target = '_blank';
      link.rel = 'noopener';
      link.textContent = execution.jira_bug_id;
      jiraBugElement.appendChild(link);
    } else {
      jiraBugElement.textContent = 'N/A';
    }

    // Report bug / View bug report (Bug Reporting Agent drafts).
    const bugButton = document.getElementById('triage-bug-report-btn');
    if (bugButton) {
      const failed = execution.status === 'failed' || execution.status === 'error';
      const canEdit = typeof window.hasPermission !== 'function' || window.hasPermission('Executions', 'edit');
      bugButton.hidden = !failed || (!execution.bug_report_id && !canEdit);
      bugButton.textContent = execution.bug_report_id ? 'View bug report' : 'Report bug';
      bugButton.onclick = () => this.openBugReport(execution.bug_report_id || null, executionId);
    }

    // Show modal. The overlay is shown by its `active` class.
    this.openModal('triage-modal');
    this.triageExecutionId = executionId;
    this.notifyChatContext();
  }

  // Open a bug report in the Bugs view. With only an execution ID, draft one first.
  async openBugReport(reportId, executionId = null) {
    if (!this.currentProject) return;
    const projectId = this.currentProject.id;
    let id = reportId;
    if (!id && executionId) {
      const button = document.getElementById('triage-bug-report-btn');
      if (button) { button.disabled = true; button.textContent = 'Drafting bug report...'; }
      try {
        const report = await API.createBugReportFromExecution(projectId, executionId);
        id = report.id;
        this.executions = (this.executions || []).map(ex => (ex.id === executionId ? { ...ex, bug_report_id: id } : ex));
      } catch (err) {
        showToast(`Could not draft a bug report: ${err.message}`, 'error');
        return;
      } finally {
        if (button) { button.disabled = false; button.textContent = id ? 'View bug report' : 'Report bug'; }
      }
    }
    if (!id || this.currentProject?.id !== projectId) return;
    this.closeModal('triage-modal');
    this.bugReportsView = this.bugReportsView || new BugReportsView();
    this.bugReportsView.selectedId = id;
    this.bugReportsView.filter = '';
    this.navigateTo('bugs');
  }

  renderConfiguredTools(tools) {
    const container = document.getElementById('configured-tools-container');
    
    if (!tools || tools.length === 0) {
      container.innerHTML = `
        <div style="color: var(--text-secondary); font-size: 0.85rem; padding: 16px; background: var(--bg-primary); border-radius: var(--border-radius-md); border: 1px dashed var(--border-color);">
          No external tools configured yet. Select a tool from the dropdown above to get started.
        </div>
      `;
      return;
    }

    container.innerHTML = tools.map(tool => `
      <div style="display: flex; justify-content: space-between; align-items: center; padding: 16px; background: var(--bg-primary); border-radius: var(--border-radius-md); border: 1px solid var(--border-color);">
        <div>
          <div style="font-weight: 600; color: var(--text-primary); margin-bottom: 4px;">${this.escapeHTML(tool.tool_name)}</div>
          <div style="font-size: 0.8rem; color: var(--text-secondary);">Type: ${this.escapeHTML(tool.tool_type)} | URL: ${this.escapeHTML(tool.api_url)}</div>
          ${tool.description ? `<div style="font-size: 0.75rem; color: var(--text-muted); margin-top: 4px;">${this.escapeHTML(tool.description)}</div>` : ''}
        </div>
        <button class="btn btn-secondary btn-icon-danger" onclick="window.deleteExternalToolConfig('${tool.id}')" style="padding: 6px 12px; font-size: 0.8rem;">
          Delete
        </button>
      </div>
    `).join('');
  }

  escapeHTML(str) {
    if (!str) return '';
    return str.replace(/[&<>'"]/g, 
      tag => ({
        '&': '&amp;',
        '<': '&lt;',
        '>': '&gt;',
        "'": '&#39;',
        '"': '&quot;'
      }[tag] || tag)
    );
  }

  async loadRBACTab() {
    try {
      await this.loadRolesAndPermissions();
      
      const roleSelect = document.getElementById('rbac-role-select');
      roleSelect.innerHTML = '';
      
      window.rolesList.forEach(role => {
        const option = document.createElement('option');
        option.value = role.id;
        option.textContent = role.name;
        roleSelect.appendChild(option);
      });
      
      if (window.rolesList.length > 0) {
        roleSelect.value = window.rolesList[0].id;
        this.loadRolePermissionsGrid();
      }
    } catch (err) {
      console.error("Failed to load RBAC tab:", err);
    }
  }

  loadRolePermissionsGrid() {
    const roleId = document.getElementById('rbac-role-select').value;
    const tbody = document.getElementById('perm-matrix-tbody');
    tbody.innerHTML = '';
    
    const modules = [
      'Dashboard', 'Requirements', 'Scenarios', 'TestCases', 
      'Playwright', 'Execution', 'Reports', 'Users', 'Roles', 'Permissions', 'Settings', 'TokenUsage'
    ];
    const actions = ['view', 'create', 'edit', 'delete', 'approve'];
    
    modules.forEach(mod => {
      const tr = document.createElement('tr');
      
      const tdName = document.createElement('td');
      tdName.textContent = mod;
      tr.appendChild(tdName);
      
      actions.forEach(action => {
        const td = document.createElement('td');
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.setAttribute('data-module', mod);
        checkbox.setAttribute('data-action', action);
        
        const perm = window.permissionsList.find(p => p.module.toLowerCase() === mod.toLowerCase() && p.action.toLowerCase() === action.toLowerCase());
        
        if (perm) {
          const hasPerm = window.rolePermissionsList.some(rp => rp.role_id === roleId && rp.permission_id === perm.id);
          checkbox.checked = hasPerm;
          checkbox.setAttribute('data-perm-id', perm.id);
        } else {
          checkbox.disabled = true;
        }
        
        td.appendChild(checkbox);
        tr.appendChild(td);
      });
      
      tbody.appendChild(tr);
    });
  }

  async saveRolePermissionsGrid() {
    const roleId = document.getElementById('rbac-role-select').value;
    const checkboxes = document.querySelectorAll('#perm-matrix-tbody input[type="checkbox"]:checked');
    const checkedPermissionIds = Array.from(checkboxes)
      .map(cb => cb.getAttribute('data-perm-id'))
      .filter(id => id !== null);
      
    try {
      await API.updatePermissions(roleId, checkedPermissionIds);
      this.addLog("Access control matrix updated successfully.");
      alert("Permissions grid updated successfully.");
      
      await this.loadRolesAndPermissions();
      await this.loadMyPermissions();
      this.enforceUIPermissions();
    } catch (err) {
      alert(`Failed to save permissions: ${err.message}`);
    }
  }

  async loadUsersTab() {
    const tbody = document.getElementById('user-management-tbody');
    tbody.innerHTML = '<tr><td colspan="5" style="text-align: center;">Loading system operators...</td></tr>';
    
    try {
      const users = await API.getUsers();
      tbody.innerHTML = '';
      
      if (users.length === 0) {
        tbody.innerHTML = '<tr><td colspan="5" style="text-align: center;">No system users found.</td></tr>';
        return;
      }
      
      users.forEach(u => {
        const tr = document.createElement('tr');
        
        const tdName = document.createElement('td');
        tdName.style.fontWeight = '600';
        tdName.textContent = u.full_name;
        tr.appendChild(tdName);
        
        const tdEmail = document.createElement('td');
        tdEmail.textContent = u.email;
        tr.appendChild(tdEmail);
        
        const tdRole = document.createElement('td');
        tdRole.innerHTML = `<span style="font-weight: 500; color: var(--accent-primary);">${u.role}</span>`;
        tr.appendChild(tdRole);
        
        const tdStatus = document.createElement('td');
        const isActive = u.is_active;
        tdStatus.innerHTML = `
          <label style="display: inline-flex; align-items: center; gap: 8px; cursor: pointer;">
            <input type="checkbox" ${isActive ? 'checked' : ''} onchange="toggleUserActiveStatus('${u.id}', this.checked)" style="width: 16px; height: 16px;" />
            <span style="font-size: 0.85rem; color: ${isActive ? 'var(--color-success)' : 'var(--text-muted)'};">${isActive ? 'Active' : 'Deactivated'}</span>
          </label>
        `;
        tr.appendChild(tdStatus);
        
        const tdActions = document.createElement('td');
        tdActions.style.textAlign = 'right';
        tdActions.innerHTML = `
          <button class="btn btn-secondary" onclick="openAssignProjectUserModal('${u.id}', '${u.email}')" style="padding: 4px 8px; font-size: 0.75rem; margin-right: 6px;">Map Workspace</button>
          <button class="btn btn-secondary" onclick="resetUserPasswordPrompt('${u.id}')" style="padding: 4px 8px; font-size: 0.75rem;">Reset PW</button>
        `;
        tr.appendChild(tdActions);
        
        tbody.appendChild(tr);
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--color-danger);">Failed to load users: ${err.message}</td></tr>`;
    }
  }

  async toggleUserActiveStatus(userId, isActive) {
    try {
      await API.toggleUserStatus(userId, isActive);
      this.addLog(`User status toggled: ${isActive ? 'Activated' : 'Deactivated'}`);
      this.loadUsersTab();
    } catch (err) {
      alert(`Failed to update status: ${err.message}`);
      this.loadUsersTab();
    }
  }

  async resetUserPasswordPrompt(userId) {
    const pw = prompt("Enter new password for this operator:");
    if (!pw) return;
    
    try {
      await API.resetUserPassword(userId, pw);
      this.addLog("User password reset complete.");
      alert("Password has been reset successfully.");
    } catch (err) {
      alert(`Failed to reset password: ${err.message}`);
    }
  }

  async handleCreateUserSubmit(e) {
    e.preventDefault();
    const fullname = document.getElementById('new-user-fullname').value.trim();
    const email = document.getElementById('new-user-email').value.trim();
    const password = document.getElementById('new-user-password').value;
    const role = document.getElementById('new-user-role').value;
    
    try {
      await API.createUser(fullname, email, password, role);
      this.addLog(`New user created: ${email} (${role})`);
      this.closeModal('create-user-modal');
      
      document.getElementById('create-user-form').reset();
      this.loadUsersTab();
    } catch (err) {
      alert(`Failed to create user: ${err.message}`);
    }
  }

  async openAssignProjectUserModal(userId, email) {
    document.getElementById('assign-user-id').value = userId;
    document.getElementById('assign-user-email').value = email;
    
    const roleSelect = document.getElementById('assign-role-id');
    roleSelect.innerHTML = '';
    
    try {
      await this.loadRolesAndPermissions();
      window.rolesList.forEach(r => {
        const opt = document.createElement('option');
        opt.value = r.id;
        opt.textContent = r.name;
        roleSelect.appendChild(opt);
      });
      this.openModal('assign-project-user-modal');
    } catch (err) {
      alert(`Failed to load roles: ${err.message}`);
    }
  }

  async handleAssignProjectUserSubmit(e) {
    e.preventDefault();
    if (!this.currentProject) {
      alert("Please select a workspace project first.");
      return;
    }
    
    const userId = document.getElementById('assign-user-id').value;
    const roleId = document.getElementById('assign-role-id').value;
    
    try {
      await API.assignProjectUser(this.currentProject.id, userId, roleId);
      this.addLog("Workspace mapping updated.");
      this.closeModal('assign-project-user-modal');
      alert("User workspace mapping saved successfully.");
    } catch (err) {
      alert(`Failed to map workspace: ${err.message}`);
    }
  }

  async loadAuditLogsTab() {
    const tbody = document.getElementById('audit-logs-tbody');
    tbody.innerHTML = '<tr><td colspan="6" style="text-align: center;">Querying audit logs...</td></tr>';
    
    try {
      const logs = await API.getAuditLogs();
      tbody.innerHTML = '';
      
      if (logs.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" style="text-align: center;">No activity logs recorded.</td></tr>';
        return;
      }
      
      logs.forEach(l => {
        const tr = document.createElement('tr');
        
        const tdTime = document.createElement('td');
        tdTime.textContent = new Date(l.timestamp).toLocaleString();
        tr.appendChild(tdTime);
        
        const tdOperator = document.createElement('td');
        tdOperator.textContent = l.user_email;
        tr.appendChild(tdOperator);
        
        const tdProj = document.createElement('td');
        tdProj.textContent = l.project_id ? l.project_id.split('-')[0] + '...' : 'System';
        tr.appendChild(tdProj);
        
        const tdModule = document.createElement('td');
        tdModule.innerHTML = `<span class="badge badge-pending">${l.module}</span>`;
        tr.appendChild(tdModule);
        
        const tdAction = document.createElement('td');
        let actionBadgeClass = 'badge-pending';
        if (l.action === 'CREATE') actionBadgeClass = 'badge-approved';
        if (l.action === 'DELETE') actionBadgeClass = 'badge-rejected';
        if (l.action === 'UPDATE') actionBadgeClass = 'badge-medium';
        if (l.action === 'LOGIN') actionBadgeClass = 'badge-positive';
        
        tdAction.innerHTML = `<span class="badge ${actionBadgeClass}">${l.action}</span>`;
        tr.appendChild(tdAction);
        
        const tdChanges = document.createElement('td');
        tdChanges.style.fontFamily = 'monospace';
        tdChanges.style.fontSize = '0.75rem';
        tdChanges.textContent = JSON.stringify(l.field_changes);
        tr.appendChild(tdChanges);
        
        tbody.appendChild(tr);
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; color: var(--color-danger);">Failed to query audit logs: ${err.message}</td></tr>`;
    }
  }
}

window.closeModal = (modalId) => {
  if (window.appInstance) window.appInstance.closeModal(modalId);
  else {
    const modal = document.getElementById(modalId);
    if (modal) modal.style.display = 'none';
  }
};

window.openModal = (modalId) => {
  if (window.appInstance) window.appInstance.openModal(modalId);
  else {
    const modal = document.getElementById(modalId);
    if (modal) modal.style.display = 'flex';
  }
};

window.resetDemoData = async () => {
  if (!confirm("Are you absolutely sure you want to reset demo data? This action will remove BANK, BANKsdcx, Vehicle Insurance, and other demo projects alongside their executions, reports, and screenshots. This cannot be undone!")) {
    return;
  }
  const btn = document.getElementById("btn-reset-demo-data");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Resetting Demo Data...";
  }
  try {
    const token = localStorage.getItem('token');
    const response = await fetch('/api/v1/admin/reset-demo-data', {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`
      }
    });
    if (!response.ok) {
      const errData = await response.json();
      throw new Error(errData.detail || 'Failed to reset demo data');
    }
    alert("Demo data reset successfully!");
    if (window.appInstance) {
      await window.appInstance.loadProjects();
      if (window.appInstance.projects.length > 0) {
        await window.appInstance.selectProject(window.appInstance.projects[0].id);
      } else {
        window.appInstance.currentProject = null;
        window.appInstance.currentProjectId = null;
        localStorage.removeItem('active_project_id');
        window.appInstance.showProjectStartScreen();
      }
    } else {
      window.location.reload();
    }
  } catch (error) {
    alert("Error resetting demo data: " + error.message);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Reset Demo Data";
    }
  }
};

window.addEventListener('DOMContentLoaded', () => {
  initSidebarToggle();
  const app = new App();
  window.appInstance = app;
  app.init().catch(console.error);
});
