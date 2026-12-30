import React, { useState, useEffect } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';
import { isNavPathActive } from '../../utils/navActive';
import {
  LucideLayoutDashboard, LucideTruck, LucideNavigation, LucideCalendarCheck,
  LucideDollarSign, LucideFuel, LucideFileText, LucideWrench, LucideAlertOctagon, LucideAlertTriangle,
  LucidePackage, LucideBuilding, LucideUserCheck, LucideShieldCheck, LucideBell, LucideSettings, LucideX, LucideGlobe,
  LucideLayers, LucideTag, LucideLineChart, LucideArrowLeftRight, LucideBookOpen, LucideChevronDown, LucideChevronRight,
  LucideCompass, LucideNetwork, LucideFileCheck, LucideFileSpreadsheet, LucidePlay,
  LucideReceipt, LucideActivity, LucideCheckSquare
} from 'lucide-react';

export const NavDrawer = ({ isOpen, isVisible = true, isMobileOpen, onClose }) => {
  const { hasPermission, isAdmin } = useAuth();
  const location = useLocation();
  const { pathname, search } = location;
  const activeMobile = isMobileOpen !== undefined ? isMobileOpen : isOpen;
  const activeVisible = isVisible !== undefined ? isVisible : true;
  const canSee = (perm) => isAdmin || !perm || (Array.isArray(perm) ? perm.some(p => hasPermission(p)) : hasPermission(perm));

  const searchParams = new URLSearchParams(search);
  const currentTab = searchParams.get('tab') || (pathname.includes('/execution') ? 'execution' : 'planning');

  const isTaskRoute = (pathname === '/tasks' || pathname.startsWith('/tasks/planning') || pathname.startsWith('/tasks/execution')) &&
    !['/tasks/hindrance', '/tasks/otn', '/tasks/ccn'].includes(pathname);
  const isExecutionTab = isTaskRoute && currentTab === 'execution';
  const isPlanningTab = isTaskRoute && currentTab === 'planning';

  const isTaskItemActive = (path) => {
    if (path === '/tasks/planning') return isPlanningTab;
    if (path === '/tasks/execution') return isExecutionTab;
    return pathname.startsWith(path);
  };

  const [collapsedSections, setCollapsedSections] = useState(() => {
    try {
      const saved = localStorage.getItem('hero_collapsed_nav_sections');
      return saved ? JSON.parse(saved) : {};
    } catch {
      return {};
    }
  });

  const toggleSection = (title) => {
    setCollapsedSections(prev => {
      const next = { ...prev, [title]: !prev[title] };
      try {
        localStorage.setItem('hero_collapsed_nav_sections', JSON.stringify(next));
      } catch { }
      return next;
    });
  };

  const menuSections = [
    {
      title: 'Overview',
      items: [
        { label: 'Dashboard', path: '/dashboard', icon: LucideLayoutDashboard, perm: 'dashboard.view' },
        { label: 'Project Dashboard', path: '/project-dashboard', icon: LucideLayers, perm: 'dashboard.view' }
      ]
    },
    {
      title: 'Operations',
      items: [
        { label: 'Machines', path: '/machines', icon: LucideTruck, perm: 'machines.view' },
        { label: 'Machine Maintenance', path: '/operations/machine-maintenance', icon: LucideWrench, perm: 'maintenance.view' },
        { label: 'Live Tracking', path: '/tracking', icon: LucideNavigation, perm: 'tracking.view' },
        { label: 'Refuel', path: '/refuel', icon: LucideFuel, perm: 'refuel.view' },
        { label: 'Machine Shift Request', path: '/machine-shift', icon: LucideArrowLeftRight, perm: 'machine_shift.view' },
        { label: 'Depth View', path: '/chart-view', icon: LucideLineChart, perm: 'chartview.view' },
        { label: 'Attendance', path: '/attendance', icon: LucideCalendarCheck, perm: 'attendance.view' }
      ]
    },
    {
      title: 'TASK',
      isTaskSection: true,
      items: [
        { label: 'Planning', path: '/tasks/planning', icon: LucideCalendarCheck, perm: 'tasks.view' },
        { label: 'Execution', path: '/tasks/execution', icon: LucidePlay, perm: 'tasks.view' },
        { label: 'Hindrance', path: '/tasks/hindrance', icon: LucideAlertTriangle, perm: 'tasks.view' },
        { label: 'OTN', path: '/tasks/otn', icon: LucideNetwork, perm: 'tasks.view' },
        { label: 'CCN', path: '/tasks/ccn', icon: LucideFileCheck, perm: 'tasks.view' }
      ]
    },
    {
      title: 'Map View',
      items: [
        { label: 'Dashboard', path: '/map-view', icon: LucideLayoutDashboard, perm: 'mapview.dashboard' },
        { label: 'Trenching', path: '/map-view/trenching', icon: LucideGlobe, perm: 'mapview.view' },
        { label: 'Green Survey', path: '/map-view/green', icon: LucideCompass, perm: ['mapview.green_field', 'green_field.view', 'mapview.green_survey'] }
      ]
    },
    {
      title: 'Finance',
      items: [
        { label: 'Expenses', path: '/expenses', icon: LucideDollarSign, perm: 'expenses.view' },
        { label: 'Fuel Logs', path: '/fuel', icon: LucideFuel, perm: 'fuel.view' },
        { label: 'Reports', path: '/reports', icon: LucideFileText, perm: 'reports.view' }
      ]
    },
    {
      title: 'Billing',
      items: [
        {
          label: 'Reimbursement',
          path: '/billing/reimbursement/connectivity-charges',
          matchPrefix: '/billing/reimbursement',
          icon: LucideReceipt,
          perm: ['reimbursements.view', 'expenses.view'],
          children: [
            { label: 'Connectivity Charges', path: '/billing/reimbursement/connectivity-charges', perm: ['reimbursements.view', 'expenses.view'] },
            { label: 'EB Connection Charges', path: '/billing/reimbursement/eb-connection-charges', perm: ['reimbursements.view', 'expenses.view'] },
            { label: 'Energy Charges', path: '/billing/reimbursement/energy-charges', perm: ['reimbursements.view', 'expenses.view'] },
            { label: 'QA Charges', path: '/billing/reimbursement/qa-charges', perm: ['reimbursements.view', 'expenses.view'] },
            { label: 'Rent', path: '/billing/reimbursement/rent', perm: ['reimbursements.view', 'expenses.view'] },
            { label: 'ROW Charges', path: '/billing/reimbursement/row-charges', perm: ['reimbursements.view', 'expenses.view'] }
          ]
        },
        { label: 'Status', path: '/billing/status', icon: LucideActivity, perm: ['reimbursements.view', 'expenses.view'] },
        { label: 'Invoices', path: '/billing/invoices', icon: LucideFileText, perm: ['reimbursements.invoices', 'reimbursements.view'] },
        { label: 'My Action', path: '/billing/my-action', icon: LucideCheckSquare, perm: ['reimbursements.approve', 'reimbursements.view', 'expenses.approve'] }
      ]
    },
    {
      title: 'Reports',
      items: [
        { label: 'Execution Report', path: '/reports/execution', icon: LucideFileSpreadsheet, perm: 'reports.view' },
        { label: 'Blowing Report', path: '/reports/blowing', icon: LucideFileSpreadsheet, perm: 'reports.view' },
      ]
    },
    {
      title: 'Masters',
      items: [
        { label: 'Expense Categories', path: '/expense-categories', icon: LucideLayers, perm: 'expense_categories.view' },
        { label: 'Subcategories', path: '/expense-subcategories', icon: LucideTag, perm: 'expense_subcategories.view' }
      ]
    },
    {
      title: 'Workshop',
      items: [
        { label: 'Maintenance', path: '/maintenance', icon: LucideWrench, perm: 'maintenance.view' },
        { label: 'Breakdowns', path: '/breakdown', icon: LucideAlertOctagon, perm: 'breakdowns.view' },
        { label: 'Alerts', path: '/alerts', icon: LucideAlertTriangle, perm: 'alerts.view' }
      ]
    },
    {
      title: 'Inventory',
      items: [
        { label: 'Stock', path: '/stock', icon: LucidePackage, perm: 'inventory.view' }
      ]
    },
    {
      title: 'Admin',
      items: [
        { label: 'Vendors', path: '/vendors', icon: LucideBuilding, perm: 'vendors.view' },
        { label: 'Users', path: '/users', icon: LucideUserCheck, perm: 'users.view' },
        { label: 'Roles', path: '/roles', icon: LucideShieldCheck, perm: 'roles.view' }
      ]
    },
    {
      title: 'Setup',
      items: [
        { label: 'API Docs', path: '/setup/api', icon: LucideBookOpen, perm: 'api_docs.view' }
      ]
    },
    {
      title: 'Account',
      items: [
        { label: 'Notifications', path: '/notifications', icon: LucideBell, perm: 'notifications.view' },
        { label: 'Settings', path: '/settings', icon: LucideSettings, perm: 'settings.view' }
      ]
    }
  ];

  const [expandedMenus, setExpandedMenus] = useState(() => ({
    '/billing/reimbursement': true,
  }));

  const toggleSubMenu = (key) => {
    setExpandedMenus(prev => ({ ...prev, [key]: !prev[key] }));
  };

  // Auto-expand section if active route is inside it
  useEffect(() => {
    menuSections.forEach(section => {
      const hasActiveChild = section.items.some(item =>
        isNavPathActive(pathname, item.path) ||
        (item.children && item.children.some(c => isNavPathActive(pathname, c.path)))
      );
      if (hasActiveChild && collapsedSections[section.title]) {
        setCollapsedSections(prev => {
          const next = { ...prev, [section.title]: false };
          try {
            localStorage.setItem('hero_collapsed_nav_sections', JSON.stringify(next));
          } catch { }
          return next;
        });
      }
      section.items.forEach(item => {
        if (item.children && (pathname.startsWith(item.matchPrefix || item.path) || item.children.some(c => isNavPathActive(pathname, c.path)))) {
          setExpandedMenus(prev => (prev[item.matchPrefix || item.path] ? prev : { ...prev, [item.matchPrefix || item.path]: true }));
        }
      });
    });
  }, [pathname]);

  return (
    <>
      {activeMobile && <div className="drawer-backdrop" onClick={onClose} />}

      <aside className={`nav-sidebar-container ${activeMobile ? 'mobile-open' : ''} ${!activeVisible ? 'collapsed' : ''}`}>
        <div className="sidebar-brand">
          <div className="sidebar-logo">
            <div className="sidebar-mark">H</div>
            <div className="sidebar-wordmark">HERO</div>
          </div>
          <button type="button" className="header-icon-btn mobile-close-btn" onClick={onClose} aria-label="Close menu">
            <LucideX size={18} />
          </button>
        </div>

        <nav className="sidebar-nav">
          {menuSections.map((section, idx) => {
            const visibleItems = section.items.filter(item => canSee(item.perm));
            if (visibleItems.length === 0) return null;

            const isCollapsed = Boolean(collapsedSections[section.title]);

            return (
              <div key={idx} className={`nav-section ${isCollapsed ? 'is-collapsed' : ''}`}>
                <button
                  type="button"
                  className={`nav-section-header ${isCollapsed ? 'is-collapsed' : ''}`}
                  onClick={() => toggleSection(section.title)}
                  aria-expanded={!isCollapsed}
                  title={`${isCollapsed ? 'Expand' : 'Collapse'} ${section.title}`}
                >
                  <span className="nav-section-title-text">{section.title}</span>
                  <LucideChevronDown size={14} className="nav-section-chevron" />
                </button>
                {!isCollapsed && (
                  <div className="nav-section-items">
                    {section.isTaskSection ? (
                      <div className="nav-nested-tree">
                        {visibleItems.map((item) => {
                          const Icon = item.icon;
                          const isActive = isTaskItemActive(item.path);
                          return (
                            <div key={item.path} className="nav-nested-node">
                              <NavLink
                                to={item.path}
                                className={`nav-nested-btn nav-level-0 ${isActive ? 'active-leaf' : ''}`}
                                onClick={() => {
                                  if (isMobileOpen && onClose) onClose();
                                }}
                              >
                                <div className="node-left">
                                  <Icon size={18} className="node-icon" />
                                  <span className="nav-label" style={{ fontWeight: 600 }}>{item.label}</span>
                                </div>
                                <LucideChevronRight size={14} className="node-chevron" />
                              </NavLink>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      visibleItems.map((item) => {
                        const Icon = item.icon;
                        if (Array.isArray(item.children) && item.children.length > 0) {
                          const visibleChildren = item.children.filter(c => canSee(c.perm));
                          const menuKey = item.matchPrefix || item.path;
                          const isOpenSub = Boolean(expandedMenus[menuKey]);
                          const isParentActive =
                            pathname === '/billing' ||
                            pathname === '/reimbursements' ||
                            pathname.startsWith(menuKey) ||
                            visibleChildren.some(c => isNavPathActive(pathname, c.path));

                          return (
                            <div key={item.label} className="nav-nested-node">
                              <button
                                type="button"
                                className={`nav-nested-btn nav-level-0 ${isParentActive ? 'active-parent' : ''}`}
                                onClick={() => toggleSubMenu(menuKey)}
                                aria-expanded={isOpenSub}
                              >
                                <div className="node-left">
                                  <Icon size={18} className="node-icon" />
                                  <span className="nav-label">{item.label}</span>
                                </div>
                                <LucideChevronRight size={14} className={`node-chevron ${isOpenSub ? 'expanded' : ''}`} />
                              </button>
                              {isOpenSub && (
                                <div className="nav-nested-children">
                                  {visibleChildren.map((child) => {
                                    const isChildActive = isNavPathActive(pathname, child.path);
                                    return (
                                      <NavLink
                                        key={child.path}
                                        to={child.path}
                                        className={() => `nav-nested-btn nav-level-1 ${isChildActive ? 'active-leaf' : ''}`}
                                        onClick={() => {
                                          if (isMobileOpen && onClose) onClose();
                                        }}
                                      >
                                        <div className="node-left">
                                          <span className="node-bullet" />
                                          <span className="node-label">{child.label}</span>
                                        </div>
                                      </NavLink>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          );
                        }

                        const isActive = isNavPathActive(pathname, item.path);
                        return (
                          <NavLink
                            key={item.path}
                            to={item.path}
                            end={item.path === '/tasks' || item.path === '/dashboard' || item.path === '/reimbursements' || item.path === '/billing'}
                            className={() => `nav-link-item ${isActive ? 'active' : ''}`}
                            onClick={() => {
                              if (isMobileOpen && onClose) onClose();
                            }}
                          >
                            <Icon size={18} className="nav-icon" />
                            <span className="nav-label">{item.label}</span>
                          </NavLink>
                        );
                      })
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </nav>
      </aside>
    </>
  );
};
