import type { StorageContainer } from '@wherehouse/api-client'

import { QrLabelModal } from '../identifiers/QrLabelModal'

export function ContainerLabelModal({ container, onClose, token }: { container: StorageContainer; onClose: () => void; token: string }) {
  return <QrLabelModal
    code={container.code}
    key={container.id}
    name={container.name}
    onClose={onClose}
    targetId={container.id}
    targetType="container"
    token={token}
  />
}
