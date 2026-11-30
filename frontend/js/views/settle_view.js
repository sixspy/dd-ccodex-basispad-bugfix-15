window.SettleView = {
  props: ["batches"],
  emits: ["refresh"],
  data() { return { title: "日终结算", err: "" }; },
  methods: {
    async create() {
      this.err = "";
      try { await BasisAPI.createBatch({ title: this.title }); this.$emit("refresh"); }
      catch (e) { this.err = e.message; }
    },
    async lock(id) {
      this.err = "";
      try { await BasisAPI.lockBatch(id); this.$emit("refresh"); }
      catch (e) { this.err = e.message; }
    },
    async promote(id) {
      this.err = "";
      try { await BasisAPI.promoteBatch(id); this.$emit("refresh"); }
      catch (e) { this.err = e.message; this.$emit("refresh"); }
    },
    // 跨表判定：official 列与 status 列必须一致；任一「status=official 但 official=0」即双官方残留
    officialTag(r) {
      if (r.official === 1 && r.status === "official") return "官方";
      if (r.official === 0 && r.status === "official") return "双官方残留";
      if (r.official === 1) return "官方列不一致";
      return "—";
    },
    tagClass(r) {
      if (r.official === 1 && r.status === "official") return "tag ok";
      if (r.status === "official") return "tag bad";
      if (r.official === 1) return "tag warn";
      return "tag";
    }
  },
  template: `
  <div>
    <div class="panel">
      <h3>新建结算批次</h3>
      <div class="row">
        <input v-model="title" style="max-width:280px" />
        <button class="btn" @click="create">生成草稿</button>
      </div>
      <div class="err" v-if="err">{{ err }}</div>
    </div>
    <div class="panel">
      <h3>结算批次</h3>
      <p class="meta">升正走全局互斥「结算升正全局互斥」：并发双升正时另一路整笔拒写，正式官方恒唯一。</p>
      <table>
        <thead><tr><th>编码</th><th>标题</th><th>状态</th><th>官方</th><th>费率条数</th><th>MTM合计</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="r in batches" :key="r.id">
            <td>{{ r.code }}</td><td>{{ r.title }}</td><td>{{ r.status }}</td>
            <td><span :class="tagClass(r)">{{ officialTag(r) }}</span> <small>{{ r.official }}</small></td>
            <td>{{ r.funding_count }}</td><td>{{ r.mtm_total }}</td>
            <td>
              <button class="btn secondary" v-if="r.status==='draft'" @click="lock(r.id)">锁定</button>
              <button class="btn" v-if="r.status==='locked'" @click="promote(r.id)">升正</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`
};
