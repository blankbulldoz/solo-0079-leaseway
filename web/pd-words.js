// DHCPv6 前缀委派工作台的中文词表与配色（与 DHCPv4 词表分开维护）。
export const pdLabels = {
  // 委派状态
  preferred: '首选中',
  deprecated: '已过首选·仍有效',
  // 供给状态
  allocatable: '仍可委派',
  fragmented: '空位聚不成大块',
  exhausted: '空间已用完',
  // 决策原因
  granted: '新委派',
  existing: '复用持有块',
  renewed: '已续期',
  released: '已释放',
  no_matching_delegation: '没有匹配的委派',
  prefix_mismatch: '委派前缀与持有不符',
  // 履历原因
  request: '申请',
  renew: '续期',
  release: '释放',
  preferred_expiry: '首选到期·转弃用',
  valid_expiry: '有效到期·可复用',
  // 答复
  delegate: '委派',
  ack: '续期确认',
  nak: '拒绝',
  // 事件种类
  request_event: '申请',
  renew_event: '续期',
  release_event: '释放',
};

export const pdWord = key => pdLabels[key] ?? key ?? '—';

// 时间线堆叠配色：首选（绿）/ 弃用仍占用（琥珀）。
export const pdColors = {
  preferred: '#326f5c',
  deprecated: '#d5ac62',
};

export const supplyStateClass = {
  allocatable: 'state-ok',
  fragmented: 'state-fragment',
  exhausted: 'state-exhausted',
};

export const describePdReply = (reply, prefix) => [pdWord(reply), prefix].filter(Boolean).join(' ');
