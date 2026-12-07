export const labels = {
  free: '动态可用', bound: '已绑定', offered: '已提议', held: '隔离中', reserved_idle: '保留空闲',
  existing: '复用持有地址', reservation: '使用保留地址', dynamic: '动态分配',
  reservation_unavailable: '保留地址不可用', exhausted: '动态池耗尽', unknown_attachment: '未知附着',
  disabled_attachment: '停用附着', outside_pool: '地址池外', no_matching_claim: '没有匹配的占用',
  selected: '新绑定', renewed: '已续期', released: '已释放', quarantined: '已隔离', already_bound: '已绑定',
  discover: '发现', select: '请求绑定', renew: '续租', decline: '拒用', release: '释放', timeout: '到期',
  migration_seed: '迁移起始', migration_active_valid: '迁移·交班有效绑定', migration_ends_never: '迁移·永久租约',
  migration_released: '迁移·已释放', migration_expired: '迁移·交班时已到期', migration_abandoned: '迁移·弃用隔离',
  migration_unmapped: '迁移·缺映射隔离', migration_conflict: '迁移·冲突隔离', migration_unresolved: '迁移·待判定隔离',
  active_valid: '交班有效绑定', ends_never: '永久租约', expired_at_handover: '交班时已到期',
  unmapped_binding: '缺映射隔离', identity_conflict: '身份冲突隔离', duplicate_client: '重复终端冲突',
  reserved_owner_conflict: '保留属主冲突', unsupported_state: '未知状态隔离', out_of_scope: '前缀外', not_in_pool: '池外',
  absent: '无占用',
  missing: '预期答复未见', unknown: '覆盖外未知', confirmed: '确认一致', no_reply: '无预期答复',
  different: '答复有差异', unexpected: '额外答复', reply: '答复变化', lease: '租约变化', reason: '原因变化',
  ack: 'ACK', nak: 'NAK', offer: 'OFFER',
};
export const word = key => labels[key] ?? key ?? '—';
export const colors = {
  free: '#87b18f', bound: '#326f5c', offered: '#d5ac62', held: '#a76658', reserved_idle: '#b7c7bc',
};
export const describeReply = (reply, ip) => [word(reply), ip].filter(Boolean).join(' ');
