export const labels = {
  free: '动态可用', bound: '已绑定', offered: '已提议', held: '隔离中', reserved_idle: '保留空闲',
  existing: '复用持有地址', reservation: '使用保留地址', dynamic: '动态分配',
  reservation_unavailable: '保留地址不可用', exhausted: '动态池耗尽', unknown_attachment: '未知附着',
  disabled_attachment: '停用附着', outside_pool: '地址池外', no_matching_claim: '没有匹配的占用',
  selected: '新绑定', renewed: '已续期', released: '已释放', quarantined: '已隔离', already_bound: '已绑定',
  discover: '发现', select: '请求绑定', renew: '续租', decline: '拒用', release: '释放', timeout: '到期',
  missing: '预期答复未见', unknown: '覆盖外未知', confirmed: '确认一致', no_reply: '无预期答复',
  different: '答复有差异', unexpected: '额外答复', reply: '答复变化', lease: '租约变化', reason: '原因变化',
  attachment: '线路归属', pool: '池设置', occupancy: '地址占用', config: '配置改动',
  effect: '改动方式', scope: '改归属', enable: '启用线路', disable: '停用线路',
  direct: '直接', observed: '已观察到', outside: '覆盖外', covered: '覆盖内未观察',
  attested: '有来源凭据', unattested: '无来源凭据', unresolved: '来源未证实',
  outside_recording: '来源不在录制内', scope_changed: '作用域改变', enabled: '已启用', disabled: '停用',
  baseline: '有答复观察', conflicting: '观察与重放不一致', coverage_only: '仅覆盖未见答复', none: '无覆盖无观察',
  ranges: '地址范围', reserved: '保留地址', lease_ticks: '绑定时长', offer_ticks: '提议时长', hold_ticks: '隔离时长',
  origins: '来源', rooted: '追溯到改动',  ack: 'ACK', nak: 'NAK', offer: 'OFFER',
};
export const word = key => labels[key] ?? key ?? '—';
export const colors = {
  free: '#87b18f', bound: '#326f5c', offered: '#d5ac62', held: '#a76658', reserved_idle: '#b7c7bc',
};
export const describeReply = (reply, ip) => [word(reply), ip].filter(Boolean).join(' ');
