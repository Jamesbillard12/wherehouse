import type { Item } from '@wherehouse/api-client'

import { QrLabelModal } from '../identifiers/QrLabelModal'

export function ItemLabelModal({ item, onClose, token }: { item: Item; onClose: () => void; token: string }) {
  return <QrLabelModal
    code={item.code}
    key={item.id}
    name={item.name}
    onClose={onClose}
    targetId={item.id}
    targetType="item"
    token={token}
  />
}
