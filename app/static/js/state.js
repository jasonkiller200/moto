/**
 * 全域前端狀態管理 (Store)
 */

export const state = {
  vehicles: [],
  activeVehicleId: null,
  activeSubTab: "records", // 'records' | 'parts'

  // 當前選定車輛的儀表板資料
  records: [],
  parts: [],
  dueItems: [], // 保養到期提醒清單（{category, km_since, days_since, status...}）
  stats: {
    total_records: 0,
    total_cost: 0,
    latest_odometer: 0,
    last_maintenance_odometer: 0,
    total_parts: 0,
  },

  // 保養紀錄編輯狀態
  editingRecord: null,
  // 保養履歷中目前展開明細的紀錄 ID（點擊列展開，手風琴式一次一筆）
  expandedRecordId: null,
  // 保養履歷排序（預設依里程 descending，與後端回傳順序一致；點表頭可切日期／里程升冪降冪）
  recordSort: { field: "odo", dir: "desc" },

  // 零件編輯狀態
  editingPart: null,
};

export function getActiveVehicle() {
  return state.vehicles.find((v) => v.id === Number(state.activeVehicleId)) || null;
}

export function getVehicleById(id) {
  return state.vehicles.find((v) => v.id === Number(id)) || null;
}

