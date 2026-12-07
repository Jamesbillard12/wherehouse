import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { listItems, searchContainers } from '@wherehouse/api-client'

vi.mock('@wherehouse/api-client', async (importOriginal) => ({
  ...await importOriginal<typeof import('@wherehouse/api-client')>(),
  listAreas: vi.fn().mockResolvedValue([]),
  listItems: vi.fn().mockResolvedValue([]),
  listItemPlacements: vi.fn().mockResolvedValue([]),
  createItem: vi.fn().mockResolvedValue({ id: 'new-item', workspace_id: 'home', name: 'New Item', code: 'ITM-002', identifier_type: 'none', description: null, quantity: '1', unit: null, manufacturer: null, model: null, serial_number: null, notes: null, image_path: null, is_archived: false, created_at: '', updated_at: '' }),
  uploadItemImage: vi.fn().mockResolvedValue({ id: 'new-item', workspace_id: 'home', name: 'New Item', code: 'ITM-002', identifier_type: 'none', description: null, quantity: '1', unit: null, manufacturer: null, model: null, serial_number: null, notes: null, image_path: 'workspaces/home/items/new-item.jpg', is_archived: false, created_at: '', updated_at: '' }),
  searchItems: vi.fn().mockResolvedValue([{ item: { id: 'stove', workspace_id: 'home', name: 'Camping Stove', code: 'ITM-001', identifier_type: 'none', description: null, quantity: '1', unit: null, manufacturer: 'Coleman', model: null, serial_number: null, notes: null, image_path: null, is_archived: false, created_at: '', updated_at: '' }, resolved_path: 'Garage > North Wall > Shelf > Yellow Bin' }]),
  searchContainers: vi.fn().mockResolvedValue([]),
  subscribeToWorkspace: vi.fn().mockReturnValue(() => undefined),
}))

import { Dashboard } from './Dashboard'

const workspace = { id: 'home', name: 'Home', workspace_type: 'household' as const, created_at: '', updated_at: '' }
const user = { user: { id: 'user', display_name: 'Alex Owner', email: 'alex@example.com' }, authenticated_by: 'user_session' as const, device_id: null, workspaces: [{ workspace_id: 'home', role: 'owner' as const }], households: [{ workspace_id: 'home', role: 'owner' as const, household_id: 'home', relationship_type: 'owner' as const }] }

describe('Dashboard settings navigation', () => {
  beforeEach(() => history.replaceState({}, '', '/overview'))

  it.each([
    ['Browse items', '/items'],
    ['Browse locations', '/locations'],
  ])('shows printing as available and uses %s to reach the existing workflow', async (label, path) => {
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)

    const printCard = within(screen.getByText('Print labels').closest('article')!)
    expect(printCard.queryByText('Coming next')).not.toBeInTheDocument()
    expect(printCard.getByText(/choose Print QR/)).toBeInTheDocument()
    const link = printCard.getByRole('link', { name: label })
    expect(link).toHaveAttribute('href', path)
    await userEvent.click(link)
    expect(location.pathname).toBe(path)
  })

  it('switches workspaces from the header shadcn select', async () => {
    const onSelect = vi.fn()
    const secondWorkspace = { id: 'cabin', name: 'Lake Cabin', workspace_type: 'household' as const, created_at: '', updated_at: '' }
    render(<Dashboard workspace={workspace} workspaces={[workspace, secondWorkspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={onSelect} onSignOut={vi.fn()} token="token" user={user} />)

    expect(screen.queryByRole('combobox', { name: 'Select household' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Change household' }))
    await userEvent.click(screen.getByRole('option', { name: 'Lake Cabin' }))

    expect(onSelect).toHaveBeenCalledWith('cabin')
  })

  it('opens a recent item in place without navigating away from overview', async () => {
    vi.mocked(listItems).mockResolvedValueOnce([{ id: 'drill', workspace_id: 'home', name: 'Cordless Drill', code: 'ITM-003', identifier_type: 'none', description: null, quantity: '1', unit: null, manufacturer: null, model: null, serial_number: null, notes: null, image_path: null, is_archived: false, created_at: '2026-09-02T12:00:00Z', updated_at: '2026-09-02T12:00:00Z' }])
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)

    await userEvent.click(await screen.findByRole('button', { name: /Cordless Drill/ }))

    expect(location.pathname).toBe('/overview')
    expect(screen.getByRole('dialog', { name: 'Cordless Drill' })).toBeInTheDocument()
  })

  it('opens the user menu, deep-navigates, and keeps device administration off Overview', async () => {
    const signOut = vi.fn().mockResolvedValue(undefined)
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={signOut} token="token" user={user} />)

    expect(screen.queryByRole('button', { name: 'Pair a device' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Open user menu' }))
    for (const label of ['Account', 'Households', 'Preferences', 'Data & Privacy', 'About', 'Pair device', 'Sign out']) expect(screen.getByRole('menuitem', { name: label })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('menuitem', { name: 'Preferences' }))
    expect(location.pathname).toBe('/settings/preferences')
    expect(screen.getByRole('heading', { name: 'Preferences' })).toBeInTheDocument()
  })

  it('searches canonical inventory and opens a result', async () => {
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search' }), 'camp')
    expect(await screen.findByText('Camping Stove')).toBeInTheDocument()
    expect(screen.getByText('Item · Garage > North Wall > Shelf > Yellow Bin · Coleman')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Camping Stove/ }))
    await waitFor(() => expect(location.pathname).toBe('/items'))
  })

  it('waits for search submission before navigating and preserves the Items context', async () => {
    const { unmount } = render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.click(screen.getByRole('searchbox', { name: 'Search' }))
    expect(location.pathname).toBe('/overview')
    await userEvent.keyboard('{Enter}')
    expect(location.pathname).toBe('/locations')

    unmount()
    history.replaceState({}, '', '/items')
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.click(screen.getByRole('searchbox', { name: 'Search' }))
    await userEvent.keyboard('{Enter}')
    expect(location.pathname).toBe('/items')
  })

  it('finds and opens settings from header search', async () => {
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search' }), 'privacy')
    await userEvent.click(await screen.findByRole('button', { name: /Data & Privacy/ }))
    expect(location.pathname).toBe('/settings/privacy')
  })

  it('renders and opens a container search result', async () => {
    vi.mocked(searchContainers).mockResolvedValueOnce([{ container: { id: 'bin', area_id: 'garage', zone_id: null, name: 'Yellow Bin', code: 'BIN-001', container_type: 'bin', identifier_type: 'none', description: null, image_path: null, is_movable: true, is_out_of_space: false, is_archived: false, created_at: '', updated_at: '' }, resolved_path: 'Garage > Shelf > Yellow Bin' }])
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search' }), 'yellow')
    expect(await screen.findByText('Container · Garage > Shelf > Yellow Bin')).toBeInTheDocument()
    await userEvent.click(screen.getByText('Yellow Bin').closest('button')!)
    await waitFor(() => expect(location.pathname).toBe('/locations'))
  })

  it('includes item results when searching from Locations', async () => {
    history.replaceState({}, '', '/locations')
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search' }), 'camp')
    expect(await screen.findByText('Camping Stove')).toBeInTheDocument()
    expect(screen.getByText(/Item · Garage/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Camping Stove/ }))
    expect(location.pathname).toBe('/locations')
    expect(screen.getByRole('dialog', { name: 'Camping Stove' })).toBeInTheDocument()
  })

  it('opens item search results in place on Items', async () => {
    history.replaceState({}, '', '/items')
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search' }), 'camp')
    await userEvent.click(await screen.findByRole('button', { name: /Camping Stove/ }))
    expect(location.pathname).toBe('/items')
    expect(screen.getByRole('dialog', { name: 'Camping Stove' })).toBeInTheDocument()
  })

  it('keeps the current page when sidebar item creation is cancelled', async () => {
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.click(screen.getByRole('button', { name: 'Add new' }))
    await userEvent.click(screen.getByRole('menuitem', { name: /Item/ }))
    expect(location.pathname).toBe('/overview')
    expect(screen.getByText('Quick create')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Add an item' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(location.pathname).toBe('/overview')
    expect(screen.queryByRole('heading', { name: 'Add an item' })).not.toBeInTheDocument()
  })

  it('opens area creation from the sidebar create menu', async () => {
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)

    await userEvent.click(screen.getByRole('button', { name: 'Add new' }))
    expect(screen.getByRole('menuitem', { name: /Zone/ })).toBeDisabled()
    expect(screen.getByRole('menuitem', { name: /Container/ })).toBeDisabled()
    await userEvent.click(screen.getByRole('menuitem', { name: /Area/ }))

    expect(location.pathname).toBe('/overview')
    expect(await screen.findByRole('heading', { name: 'Add an area' })).toBeInTheDocument()
  })

  it('creates an item without navigating away from the current page', async () => {
    render(<Dashboard workspace={workspace} workspaces={[workspace]} isOwner onCreateWorkspace={vi.fn()} onSelect={vi.fn()} onSignOut={vi.fn()} token="token" user={user} />)
    await userEvent.click(screen.getByRole('button', { name: 'Add new' }))
    await userEvent.click(screen.getByRole('menuitem', { name: /Item/ }))
    await userEvent.type(await screen.findByRole('textbox', { name: 'Name' }), 'New Item')
    await userEvent.click(screen.getByRole('button', { name: 'Create item' }))
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Add an item' })).not.toBeInTheDocument())
    expect(location.pathname).toBe('/overview')
  })
})
