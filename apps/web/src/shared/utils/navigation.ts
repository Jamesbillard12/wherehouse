export type SettingsSection = 'account' | 'workspaces' | 'storage' | 'network-storage' | 'backups' | 'printers' | 'system' | 'preferences' | 'privacy' | 'about'
export type DashboardView = 'overview' | 'items' | 'locations' | 'checkouts' | 'transfers' | 'settings'

export function settingsSectionFromLocation(): SettingsSection {
  const section = location.pathname.split('/')[2]
  return section === 'workspaces' || section === 'storage' || section === 'network-storage' || section === 'backups' || section === 'printers' || section === 'system' || section === 'preferences' || section === 'privacy' || section === 'about' ? section : 'account'
}

export function viewFromLocation(): DashboardView {
  if (location.pathname === '/items') return 'items'
  if (location.pathname === '/locations') return 'locations'
  if (location.pathname === '/transfers') return 'transfers'
  if (location.pathname === '/checkouts') return 'checkouts'
  return location.pathname.startsWith('/settings') ? 'settings' : 'overview'
}
