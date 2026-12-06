export const labels = {
  free: '动态可用', bound: '已绑定', offered: '已提议', held: '隔离中', reserved_idle: '保留空闲',
  existing: '复用持有地址', reservation: '使用保留地址', dynamic: '动态分配',
  reservation_unavailable: '保留地址不可用', exhausted: '动态池耗尽', unknown_attachment: '未知附着',
  disabled_attachment: '停用附着', outside_pool: '地址池外', no_matching_claim: '没有匹配的占用',
  selected: '新绑定', renewed: '已续期', released: '已释放', quarantined: '已隔离', already_bound: '已绑定',
  discover: '发现', select: '请求绑定', renew: '续租', decline: '拒用', release: '释放', timeout: '到期',
  missing: '预期答复未见', unknown: '覆盖外未知', confirmed: '确认一致', no_reply: '无预期答复',
  different: '答复有差异', unexpected: '额外答复', reply: '答复变化', lease: '租约变化', reason: '原因变化',
  ack: 'ACK', nak: 'NAK', offer: 'OFFER',
  possible: '只能算可能', unpaired: '无法配对', certain: '每次配对都用', tentative: '配对可换',
  batch: '批次答复', observation: '事件观察', shortfall: '证据缺口', paired_batch: '已入配对',
};
export const word = key => labels[key] ?? key ?? '—';
export const colors = {
  free: '#87b18f', bound: '#326f5c', offered: '#d5ac62', held: '#a76658', reserved_idle: '#b7c7bc',
};
export const describeReply = (reply, ip) => [word(reply), ip].filter(Boolean).join(' ');
