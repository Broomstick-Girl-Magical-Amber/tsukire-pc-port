// Draws (docs/NVN.md, N6): replays the bind, state and draw commands of nvn_state.cpp into Vulkan. Everything a draw
// reads from guest memory (vertices, indices, uniform and storage buffers, textures) is copied at replay time into
// the submit's upload buffer: the replay runs right when the game submits and is waited for, so the memory holds
// what the GPU would have read. Render targets become a dynamic-rendering pass, begun at the first draw and ended
// before any transfer.
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <cstring>
#include <set>
#include <map>  // AP_SHADER_CENSUS

#include "nvn_draw_state.h"
#include "nvn_ultrawide.h"
#include "platform.h"

namespace nx::nvn {

using namespace nx::vk;

// The replay state shared with nvn_draw_trace.cpp (nvn_draw_state.h).
namespace replay {

State g_state;
Stats g_stats;

const uint8_t* guest_bytes(uint64_t gpu) {
    uint64_t off = 0;
    MemoryPool* p = pool_at_gpu(gpu, &off);
    uint64_t host = p ? pool_host(*p, off) : 0;
    return host ? reinterpret_cast<const uint8_t*>(host) : nullptr;
}

}  // namespace replay

// AP_MOUSE_BACK (apply_mouse_back.py): the last frame (+ 1) in which a draw sampled a texture the HUD patch tags: the
// help bar's atlas, on screen only while a submenu is open. hle_hid_tsuki.cpp asks nx_help_bar_visible(): with the bar up
// the right mouse button goes back (B) instead of opening the system menu (Y). NX_MOUSE_BACK=0 turns the scan off.
namespace {
std::atomic<uint64_t> g_help_bar_frame{0};
}  // namespace

extern "C" bool nx_help_bar_visible() {
    const uint64_t t = g_help_bar_frame.load(std::memory_order_relaxed);
    return t != 0 && g_frame.load(std::memory_order_relaxed) + 1 - t <= 3;
}

using namespace replay;

namespace {

bool g_rendering = false;
bool g_render_pass = false;
bool g_vertex_pending = false;  // a narrow pass-end barrier since the last one that covers vertex stages (G4)
uint64_t g_pass_serial = 0, g_vertex_visible_at = 0;  // pass ends so far; the serial a full barrier covered
uint64_t g_vertex_barriers = 0;

// Off by default (NX_PASS_BARRIER_NARROW=1 turns it on): the first S23 run with it showed a black band over the course
// background in 2 of 28 frames (phone_n6def, 15000 and 16200), a timing-dependent hazard of the DEBUG-2 #71 class.
bool narrow_pass_barrier() {
    static const bool on = std::getenv("NX_PASS_BARRIER_NARROW") != nullptr;
    return on;
}

// A vertex shader sampling a rendered image after a narrow pass-end barrier: the pass ends (it cannot take a barrier
// inside) and the writes so far are made visible to the vertex stages.
void vertex_read_barrier(VkCommandBuffer cb, const ShaderInfo* vs);  // the open pass is a render pass object (nvn_renderpass.cpp), not dynamic rendering
Targets g_pass;           // what the open pass renders to
GpuImage* g_pass_images[9];  // their images (8: depth), resolved once per pass for gather_textures
uint32_t g_pass_written = 0;  // targets the open pass's draws wrote: bit c colour c, bit 8 depth
uint64_t g_pass_ends[8];  // passes ended, by draw_end_rendering reason
uint64_t g_submit_ns = 0;  // when the submit being replayed started
VkExtent2D g_pass_extent{};

// What this submit's command buffer already has bound and set. Vulkan keeps the pipeline, vertex and index buffers
// and dynamic state of a command buffer across its dynamic-rendering passes, and most draws repeated what the draw
// before them set (the vertex streams and the viewport of a whole pass): only what differs is recorded. Forgotten
// at each submit, on another command buffer, and when something else binds a pipeline there (the masked clear's
// fullscreen draw, nvn_mask_clear.cpp). NX_DRAW_SLOW: forgotten before every draw.
struct Bound {
    VkCommandBuffer cb = VK_NULL_HANDLE;
    VkPipeline pipeline = VK_NULL_HANDLE;
    uint32_t vertex_set = 0;  // bit s: binding s holds vertex[s]
    Upload vertex[16];
    bool has_index = false, has_dynamic = false;
    Upload index;
    VkIndexType index_type = VK_INDEX_TYPE_UINT16;
    VkViewport viewport{};
    VkRect2D scissor{};
    float blend[4] = {};
    uint32_t raster[10] = {};  // raster_dynamic's inputs: stencil reference and masks per face, the depth bias
} g_bound;
uint64_t g_state_set = 0, g_state_kept = 0;  // state commands recorded and left out, for the log

template <typename T>
bool same_bytes(const T& a, const T& b) { return std::memcmp(&a, &b, sizeof(T)) == 0; }

void bind_vertex(VkCommandBuffer cb, uint32_t binding, const Upload& u) {
    Upload& now = g_bound.vertex[binding];
    if ((g_bound.vertex_set >> binding & 1) && now.buffer == u.buffer && now.offset == u.offset) {
        g_state_kept++;
        return;
    }
    VkDeviceSize off = u.offset;
    p_vkCmdBindVertexBuffers(cb, binding, 1, &u.buffer, &off);
    now = u, g_bound.vertex_set |= 1u << binding, g_state_set++;
}

// Viewport, scissor, blend constants and the rasterizer's dynamic state (every pipeline declares them dynamic).
void set_dynamic(VkCommandBuffer cb, const VkViewport& vp, const VkRect2D& sc) {
    Bound& b = g_bound;
    const State& s = g_state;
    uint32_t raster[10] = {s.stencil_ref[0],        s.stencil_ref[1],        s.stencil_compare_mask[0],
                          s.stencil_compare_mask[1], s.stencil_write_mask[0], s.stencil_write_mask[1]};
    std::memcpy(raster + 6, &s.bias_factor, 4), std::memcpy(raster + 7, &s.bias_units, 4);
    std::memcpy(raster + 8, &s.bias_clamp, 4);
    bool slack = s.depth.depth_test && equal_slack_pass(s.depth);
    raster[9] = slack;
    bool all = !b.has_dynamic;
    b.has_dynamic = true;
    auto differs = [&](bool d) { return (all || d) ? (g_state_set++, true) : (g_state_kept++, false); };
    if (differs(!same_bytes(b.viewport, vp))) p_vkCmdSetViewport(cb, 0, 1, &vp), b.viewport = vp;
    if (differs(!same_bytes(b.scissor, sc))) p_vkCmdSetScissor(cb, 0, 1, &sc), b.scissor = sc;
    if (differs(std::memcmp(b.blend, s.blend_color, sizeof b.blend) != 0))
        p_vkCmdSetBlendConstants(cb, s.blend_color), std::memcpy(b.blend, s.blend_color, sizeof b.blend);
    if (differs(std::memcmp(b.raster, raster, sizeof raster) != 0))  // stencil reference and masks, depth bias
        raster_dynamic(cb, slack), std::memcpy(b.raster, raster, sizeof raster);  // (nvn_raster.cpp)
}

void begin_rendering(VkCommandBuffer cb, const Targets& t) {
    if (clears_pending_other(t)) clears_flush(cb);  // other targets' clears first, in order
    // An image never written (layout UNDEFINED) has nothing to load: loadOp CLEAR to zero, not a LOAD of whatever
    // the memory held (G3, docs/nvn/DEBUG.md #50); a pending clear still wins (clears_apply). Env: bisecting.
    static const bool load_undefined = std::getenv("NX_UNDEFINED_LOAD") != nullptr;
    uint32_t fresh = 0;  // bit c colour c, bit 8 depth: begun cleared to 0 (depth 0, stencil 0)
    VkRenderingAttachmentInfo colors[8]{};
    VkRenderingAttachmentInfo depth{VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO};
    VkExtent2D extent{UINT32_MAX, UINT32_MAX};
    VkFormat formats[8]{};  // the views' (render pass objects)
    for (uint32_t k = 0; k < t.color_count; k++) {
        colors[k].sType = VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO;
        GpuImage* img = t.colors[k] ? image_of(t.colors[k]) : nullptr;
        g_pass_images[k] = img;
        if (!img) continue;
        if (img->layout == VK_IMAGE_LAYOUT_UNDEFINED && !load_undefined) fresh |= 1u << k;
        transition(cb, *img, VK_IMAGE_LAYOUT_GENERAL);  // rendered images stay GENERAL (sampled while rendered)
        img->rendered = true;
        uint32_t level = std::min<uint32_t>(t.views.level[k], img->levels - 1);
        formats[k] = view_format(*img, t.views.format[k]);
        colors[k].imageView = attachment_view(*img, level, t.views.layer[k], formats[k]);
        // NX_TRACE_CUBES=<first frame>: writes into cube images from that frame on. With 400 from the start, the log
        // ran out at the first 3D scene (frame ~171) and never reached a course load.
        static const char* trace_cubes = std::getenv("NX_TRACE_CUBES");
        static const uint64_t cube_from = trace_cubes ? std::strtoull(trace_cubes, nullptr, 10) : 0;
        static int cube_logs = 0;
        if (trace_cubes && (img->view_type == VK_IMAGE_VIEW_TYPE_CUBE || img->view_type == VK_IMAGE_VIEW_TYPE_CUBE_ARRAY) &&
            g_frame >= cube_from && cube_logs++ < 2000)
            log("cubes: render into %llx level %u layer %u (%ux%u, %u levels, %u layers) view %s",
                (unsigned long long)t.colors[k], level, t.views.layer[k], img->width, img->height, img->levels,
                img->layers, colors[k].imageView == img->view ? "WHOLE IMAGE (fallback)" : "ok");
        colors[k].imageLayout = VK_IMAGE_LAYOUT_GENERAL;
        colors[k].loadOp = fresh >> k & 1 ? VK_ATTACHMENT_LOAD_OP_CLEAR : VK_ATTACHMENT_LOAD_OP_LOAD;
        colors[k].storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        extent = {std::min(extent.width, std::max(1u, img->width >> level)),
                  std::min(extent.height, std::max(1u, img->height >> level))};
    }
    GpuImage* dimg = t.depth ? image_of(t.depth) : nullptr;
    g_pass_images[8] = dimg;
    if (dimg && dimg->aspect != VK_IMAGE_ASPECT_COLOR_BIT) {
        if (dimg->layout == VK_IMAGE_LAYOUT_UNDEFINED && !load_undefined) fresh |= 1u << 8;
        transition(cb, *dimg, VK_IMAGE_LAYOUT_GENERAL);
        dimg->rendered = true;
        uint32_t level = std::min<uint32_t>(t.views.level[8], dimg->levels - 1);
        depth.imageView = attachment_view(*dimg, level, t.views.layer[8]);
        depth.imageLayout = VK_IMAGE_LAYOUT_GENERAL;
        depth.loadOp = fresh >> 8 & 1 ? VK_ATTACHMENT_LOAD_OP_CLEAR : VK_ATTACHMENT_LOAD_OP_LOAD;
        depth.clearValue.depthStencil = {1.0f, 0};  // far (a fresh depth buffer; the course passes test LESS)
        depth.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
        extent = {std::min(extent.width, std::max(1u, dimg->width >> level)),
                  std::min(extent.height, std::max(1u, dimg->height >> level))};
    } else {
        dimg = nullptr;
    }
    if (extent.width == UINT32_MAX) extent = {1, 1};
    VkRenderingAttachmentInfo stencil = depth;  // same view, its own loadOp
    uint32_t cleared = clears_apply(t, colors, depth, stencil);  // pending clears of these targets: loadOp CLEAR
    VkRenderingInfo ri{VK_STRUCTURE_TYPE_RENDERING_INFO};
    ri.renderArea = {{0, 0}, extent};
    ri.layerCount = 1;
    ri.colorAttachmentCount = t.color_count;
    ri.pColorAttachments = colors;
    if (dimg) {
        if (dimg->aspect & VK_IMAGE_ASPECT_DEPTH_BIT) ri.pDepthAttachment = &depth;
        if (dimg->aspect & VK_IMAGE_ASPECT_STENCIL_BIT) ri.pStencilAttachment = &stencil;
    }
    g_render_pass = render_pass_objects();
    if (g_render_pass)
        begin_render_pass(cb, t.color_count, formats, colors, dimg ? dimg->format : VK_FORMAT_UNDEFINED, depth, stencil,
                          extent);
    else
        p_vkCmdBeginRendering(cb, &ri);
    g_rendering = true;
    g_pass_written = cleared | fresh;  // as a clear inside the pass: sampling it needs it stored first
    trace_pass("begin: cleared, fresh", t, cleared, fresh);
    g_pass = t;
    g_pass_extent = extent;
}

uint64_t g_dump_draws = 0, g_dump_request = 0;

// DispatchCompute: the bound program's compute stage over (x, y, z) groups, outside render passes, then a barrier
// so what it wrote is visible to what follows.
// The stages a draw or dispatch uses. NVN binds programs per stage (BindProgram's stage bits): the vertex
// stage may come from one program and the fragment stage from another (Tsukihime: fragment-only programs
// from .bnsh files over a vertex program embedded in main). One program in both stages is returned as is.
// apply_stage_programs.py
static const std::vector<const ShaderInfo*>* bound_shaders(bool compute) {
    const State& s = g_state;
    if (compute) return program_shaders(s.stage_program[5] ? s.stage_program[5] : s.program);
    uint64_t vp = s.stage_program[0], fp = s.stage_program[1];
    if (!vp && !fp) return program_shaders(s.program);
    if (vp == fp) return program_shaders(vp);
    static std::vector<const ShaderInfo*> mixed;  // replay thread only; read before the next draw
    mixed.clear();
    auto take = [&](uint64_t p, ShaderStage want) {
        if (const auto* sh = p ? program_shaders(p) : nullptr)
            for (const ShaderInfo* x : *sh)
                if (x->stage == want) mixed.push_back(x);
    };
    take(vp, ShaderStage::Vertex);
    take(fp, ShaderStage::Fragment);
    return &mixed;
}

// AP_SHADER_CENSUS (apply_shader_census.py): NX_SHADER_CENSUS=1 logs, every 300 frames, the shaders the replay used
// in them (fs with the vs of its first draw, cs) and how often; NX_SKIP_CS=<hash>,<hash> drops dispatches with those
// compute shaders. Both for finding the shader behind a fault seen on one GPU only. Replay thread only.
namespace {
struct CensusEntry {
    uint64_t uses = 0;
    std::string vs;
};
std::map<std::string, CensusEntry> g_census_fs, g_census_cs;
uint64_t g_census_from = ~0ull;

bool census_on() {
    static const bool on = [] {
        const char* e = std::getenv("NX_SHADER_CENSUS");
        return e && *e && *e != '0';
    }();
    return on;
}

void census_flush(uint64_t frame) {
    if (g_census_from == ~0ull) g_census_from = frame;
    if (frame < g_census_from + 300) return;
    for (const auto& [hash, e] : g_census_fs)
        log("census: frames %llu..%llu: fs %s x%llu (vs %s)", (unsigned long long)g_census_from,
            (unsigned long long)(frame - 1), hash.c_str(), (unsigned long long)e.uses, e.vs.c_str());
    for (const auto& [hash, e] : g_census_cs)
        log("census: frames %llu..%llu: cs %s x%llu", (unsigned long long)g_census_from, (unsigned long long)(frame - 1),
            hash.c_str(), (unsigned long long)e.uses);
    g_census_fs.clear();
    g_census_cs.clear();
    g_census_from = frame;
}

void census_draw(const ShaderInfo* vs, const ShaderInfo* fs) {
    if (!census_on() || !fs) return;
    census_flush(g_frame.load(std::memory_order_relaxed));
    CensusEntry& e = g_census_fs[fs->hash];
    if (!e.uses++ && vs) e.vs = vs->hash;
}

// false: the dispatch is dropped (NX_SKIP_CS)
bool census_dispatch(const ShaderInfo* cs) {
    static const std::string skip = std::getenv("NX_SKIP_CS") ? std::getenv("NX_SKIP_CS") : "";
    static bool told = false;
    if (!skip.empty() && !told) {
        told = true;
        log("census: dispatches with compute shaders %s are dropped (NX_SKIP_CS)", skip.c_str());
    }
    if (census_on()) {
        census_flush(g_frame.load(std::memory_order_relaxed));
        g_census_cs[cs->hash].uses++;
    }
    return skip.empty() || skip.find(cs->hash) == std::string::npos;
}
}  // namespace

void dispatch(VkCommandBuffer cb, const Cmd& c) {
    static const bool off = std::getenv("NX_NO_COMPUTE") != nullptr;  // debug: skip compute dispatches
    if (off) return;
    const auto* shaders = bound_shaders(true);
    const ShaderInfo* cs = nullptr;
    if (shaders)
        for (const ShaderInfo* s : *shaders)
            if (s->stage == ShaderStage::Compute) cs = s;
    if (!cs) return;
    if (!census_dispatch(cs)) return;  // AP_SHADER_CENSUS: NX_SHADER_CENSUS / NX_SKIP_CS
    uint32_t x = uint32_t(c.i[0]), y = uint32_t(c.i[1]), z = uint32_t(c.i[2]);
    const uint8_t* args = c.n == 1 ? guest_bytes(c.a[0]) : nullptr;  // indirect: {x, y, z}
    if (c.n == 1 && !args) return;
    // Written by an earlier dispatch of this submit: only the GPU knows them (vkCmdDispatchIndirect, below).
    bool gpu_args = args && !written_separate() && written_overlaps(args, 12);
    if (args && !gpu_args) std::memcpy(&x, args, 4), std::memcpy(&y, args + 4, 4), std::memcpy(&z, args + 8, 4);
    if (!gpu_args && (!x || !y || !z)) return;
    trace_compute_once(cs, x, y, z);  // 0, 0, 0 for GPU arguments
    trace_nan_dispatch(cs);
    std::vector<const ShaderInfo*> stages{cs};
    const ProgramLayout& layout = program_layout(stages);
    VkPipeline pipeline = compute_pipeline(cs, layout);
    if (!pipeline) return;
    draw_end_rendering(cb, 2);
    gather_textures(stages);
    build_sets(cb, stages, layout);
    p_vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, pipeline);
    bind_sets(cb, VK_PIPELINE_BIND_POINT_COMPUTE, layout);
    if (gpu_profile_on()) gpu_profile_mark(cb, "compute " + cs->hash);
    if (!gpu_args || !written_indirect(cb, args)) p_vkCmdDispatch(cb, x, y, z);
    if (gpu_profile_on()) gpu_profile_mark(cb, "outside passes (clears, uploads, copies)");
    VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    mb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
    mb.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
    p_vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &mb, 0,
                           nullptr, 0, nullptr);
    g_stats.dispatches++;
}

void vertex_read_barrier(VkCommandBuffer cb, const ShaderInfo* vs) {
    if (!g_vertex_pending || !vs) return;
    bool reads = false;
    for (size_t k = 0; k < g_textures.bindings.size() && !reads; k++)
        if (g_textures.bindings[k].first == vs && k < g_textures.resolved.size() && g_textures.resolved[k].texture)
            if (GpuImage* img = image_of(g_textures.resolved[k].texture))
                reads = img->rendered && img->rendered_at > g_vertex_visible_at;
    if (!reads) return;
    draw_end_rendering(cb, 1);
    VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    mb.srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT |
                       VK_ACCESS_SHADER_WRITE_BIT;
    mb.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
    p_vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT, VK_PIPELINE_STAGE_VERTEX_SHADER_BIT, 0, 1, &mb, 0,
                           nullptr, 0, nullptr);
    g_vertex_pending = false, g_vertex_barriers++, g_vertex_visible_at = g_pass_serial;
}

// NX_ORIGIN_LOWER_LEFT=1: NVN's default lower-left window origin (OpenGL's) instead of the upper-left one Wonder
// sets. apply_origin_lower_left.py
static bool origin_lower_left() {
    static const bool on = [] {
        const char* e = std::getenv("NX_ORIGIN_LOWER_LEFT");  // 1 / 0; sin ella, el default del juego
#ifdef NX_DEFAULT_ORIGIN_LOWER_LEFT  // games/<juego>/game.cmake (apply_origin_default.py)
        if (!e) return true;
#endif
        return e && e[0] == '1';
    }();
    return on;
}

// AP_FEEDBACK_COPY (apply_feedback_copy.py): a draw that samples one of its own colour targets (the game's hand-made
// blend modes read the destination) samples a copy made right before it. Sampling an attachment of the same pass is
// undefined in Vulkan; on PowerVR the read raced with the tile stores (small black squares). NX_FEEDBACK_COPY=0: off.
// Replay thread only.
struct FeedbackShadow {
    VkImage src = VK_NULL_HANDLE;  // the target's image it copies
    GpuImage* img = nullptr;
};
std::vector<FeedbackShadow> g_fb_shadows;
std::vector<std::pair<uint64_t, GpuImage*>> g_fb_grave;  // (frame_completed() when retired, image)
GpuImage* g_fb_from[8] = {};
GpuImage* g_fb_to[8] = {};
uint32_t g_fb_count = 0;  // this draw's copies (sampled_view reads them)
uint64_t g_fb_draws = 0, g_fb_copied = 0, g_fb_off = 0, g_fb_failed = 0;
std::map<std::string, uint64_t> g_fb_by_fs;

bool feedback_copy_on() {
    static const bool on = [] {
        const char* e = std::getenv("NX_FEEDBACK_COPY");
        const bool v = !(e && e[0] == '0');
        log(v ? "nvn: feedback copy on (AP_FEEDBACK_COPY; NX_FEEDBACK_COPY=0 turns it off)"
              : "nvn: feedback copy off (NX_FEEDBACK_COPY=0): draws sample the target they draw into");
        return v;
    }();
    return on;
}

void feedback_free(GpuImage* g) {
    if (!g) return;
    if (g->image) forget_image_views(*g);
    if (g->view) p_vkDestroyImageView(vk_device(), g->view, nullptr);
    if (g->image) p_vkDestroyImage(vk_device(), g->image, nullptr);
    if (g->memory) p_vkFreeMemory(vk_device(), g->memory, nullptr);
    delete g;
}

// Retired copies are freed once enough submits completed after their retirement (a few are in flight at most).
void feedback_reap() {
    const uint64_t done = frame_completed();
    for (auto it = g_fb_grave.begin(); it != g_fb_grave.end();)
        if (done >= it->first + 8) {
            feedback_free(it->second);
            it = g_fb_grave.erase(it);
        } else {
            ++it;
        }
}

// An image with the shape, format and sampling properties of `s`, rendered (GENERAL when sampled).
GpuImage* feedback_make(const GpuImage& s) {
    VkDevice d = vk_device();
    auto* g = new GpuImage();
    g->format = s.format, g->aspect = s.aspect, g->width = s.width, g->height = s.height;
    g->levels = s.levels, g->layers = s.layers, g->depth = 1, g->view_type = s.view_type;
    g->swizzle = s.swizzle, g->alpha_from_r = s.alpha_from_r, g->nvn_format = s.nvn_format;
    g->mutable_format = s.mutable_format, g->rendered = true;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    const bool cube = s.view_type == VK_IMAGE_VIEW_TYPE_CUBE || s.view_type == VK_IMAGE_VIEW_TYPE_CUBE_ARRAY;
    ci.flags = (s.mutable_format ? VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT : 0) | (cube ? VK_IMAGE_CREATE_CUBE_COMPATIBLE_BIT : 0);
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = s.format;
    ci.extent = {s.width, s.height, 1};
    ci.mipLevels = s.levels;
    ci.arrayLayers = s.layers;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.tiling = VK_IMAGE_TILING_OPTIMAL;
    ci.usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_SAMPLED_BIT;
    ci.initialLayout = VK_IMAGE_LAYOUT_UNDEFINED;
    if (p_vkCreateImage(d, &ci, nullptr, &g->image) != VK_SUCCESS) {
        g->image = VK_NULL_HANDLE;
        feedback_free(g);
        return nullptr;
    }
    VkMemoryRequirements req{};
    p_vkGetImageMemoryRequirements(d, g->image, &req);
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    ai.allocationSize = req.size;
    ai.memoryTypeIndex = memory_type(req.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    if (p_vkAllocateMemory(d, &ai, nullptr, &g->memory) != VK_SUCCESS) {
        g->memory = VK_NULL_HANDLE;
        feedback_free(g);
        return nullptr;
    }
    p_vkBindImageMemory(d, g->image, g->memory, 0);
    VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vi.image = g->image;
    vi.viewType = g->view_type;
    vi.format = g->format;
    vi.subresourceRange = {g->aspect, 0, g->levels, 0, g->layers};
    if (p_vkCreateImageView(d, &vi, nullptr, &g->view) != VK_SUCCESS) {
        g->view = VK_NULL_HANDLE;
        feedback_free(g);
        return nullptr;
    }
    return g;
}

// The copy image of a target: made on first use, made again if the target's image changed shape (the old one is
// retired, not freed at once: submits in flight may still read it).
GpuImage* feedback_image_for(const GpuImage& src) {
    for (FeedbackShadow& f : g_fb_shadows) {
        if (f.src != src.image) continue;
        GpuImage* g = f.img;
        if (g->width == src.width && g->height == src.height && g->format == src.format && g->levels == src.levels &&
            g->layers == src.layers && g->view_type == src.view_type)
            return g;
        g_fb_grave.push_back({frame_completed(), g});
        f.img = feedback_make(src);
        return f.img;
    }
    if (g_fb_shadows.size() >= 32) {  // targets come and go with scenes: the oldest copy image is retired
        g_fb_grave.push_back({frame_completed(), g_fb_shadows.front().img});
        g_fb_shadows.erase(g_fb_shadows.begin());
    }
    GpuImage* g = feedback_make(src);
    if (g) g_fb_shadows.push_back({src.image, g});
    return g;
}

// The images this draw samples that are also its colour targets (into g_fb_from); their count.
uint32_t feedback_find(const Targets& t) {
    g_fb_count = 0;
    uint32_t n = 0;
    for (const ResolvedTexture& r : g_textures.resolved) {
        if (!r.texture) continue;
        GpuImage* img = image_of(r.texture);
        if (!img || !img->rendered || !img->image || img->aspect != VK_IMAGE_ASPECT_COLOR_BIT || img->depth > 1) continue;
        bool target = false;
        for (uint32_t c = 0; c < t.color_count && c < 8 && !target; c++)
            target = t.colors[c] && image_of(t.colors[c]) == img;
        if (!target) continue;
        bool seen = false;
        for (uint32_t k = 0; k < n && !seen; k++) seen = g_fb_from[k] == img;
        if (!seen && n < 8) g_fb_from[n++] = img;
    }
    return n;
}

// Outside a render pass: the found targets copied; sampled_view then reads the copies (feedback_shadow).
void feedback_copy(VkCommandBuffer cb, uint32_t n, const ShaderInfo* fs) {
    if (!n) return;
    g_fb_draws++;
    if (g_fb_by_fs.size() < 64 || g_fb_by_fs.count(fs ? fs->hash : std::string("-"))) g_fb_by_fs[fs ? fs->hash : "-"]++;
    if (!feedback_copy_on()) {
        g_fb_off++;
        return;
    }
    feedback_reap();
    uint32_t m = 0;
    for (uint32_t k = 0; k < n; k++) {
        GpuImage* src = g_fb_from[k];
        GpuImage* dst = feedback_image_for(*src);
        if (!dst) {
            g_fb_failed++;
            continue;
        }
        const VkImageLayout back = src->layout == VK_IMAGE_LAYOUT_UNDEFINED ? VK_IMAGE_LAYOUT_GENERAL : src->layout;
        transition(cb, *src, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
        transition(cb, *dst, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        VkImageCopy regions[16];
        const uint32_t levels = std::min(src->levels, 16u);
        for (uint32_t l = 0; l < levels; l++) {
            VkImageCopy& r = regions[l];
            r = VkImageCopy{};
            r.srcSubresource = {src->aspect, l, 0, src->layers};
            r.dstSubresource = {dst->aspect, l, 0, dst->layers};
            r.extent = {std::max(1u, src->width >> l), std::max(1u, src->height >> l), 1};
        }
        p_vkCmdCopyImage(cb, src->image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, dst->image,
                         VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, levels, regions);
        transition(cb, *src, back);
        transition(cb, *dst, VK_IMAGE_LAYOUT_GENERAL);
        g_fb_from[m] = src, g_fb_to[m] = dst, m++;
    }
    g_fb_count = m;
    if (m) g_fb_copied++;
}

void feedback_done() { g_fb_count = 0; }

// With the draw statistics: what happened since the last report (nothing when no draw sampled its own target).
void feedback_log() {
    if (!g_fb_draws) return;
    std::vector<std::pair<uint64_t, std::string>> top;
    for (const auto& [hash, n] : g_fb_by_fs) top.push_back({n, hash});
    std::sort(top.rbegin(), top.rend());
    std::string list;
    for (size_t k = 0; k < top.size() && k < 8; k++) list += " " + top[k].second + " x" + std::to_string(top[k].first);
    log("nvn: feedback (AP_FEEDBACK_COPY): %llu draws sampled their own target since the last report, %llu copied, "
        "%llu not copied (NX_FEEDBACK_COPY=0), %llu without a copy image; %zu copy images; fs%s",
        (unsigned long long)g_fb_draws, (unsigned long long)g_fb_copied, (unsigned long long)g_fb_off,
        (unsigned long long)g_fb_failed, g_fb_shadows.size(), list.c_str());
    g_fb_draws = g_fb_copied = g_fb_off = g_fb_failed = 0;
    g_fb_by_fs.clear();
}

}  // namespace

// AP_FEEDBACK_COPY: for sampled_view (nvn_pipeline.cpp): the copy of `img` while a draw that samples its own target
// builds its descriptors; `img` otherwise.
GpuImage* feedback_shadow(GpuImage* img) {
    for (uint32_t k = 0; k < g_fb_count; k++)
        if (g_fb_from[k] == img) return g_fb_to[k];
    return img;
}

namespace {

bool draw(VkCommandBuffer cb, const Targets& t, uint32_t mode, bool indexed, const Cmd& c) {
    g_stats.total++;
    if (g_state.rasterizer_discard || !g_state.render_enable) return false;  // nothing reaches the targets
    const auto* shaders = bound_shaders(false);
    if (!shaders || shaders->empty()) {
        g_stats.no_program++;
        return false;
    }
    const ShaderInfo* vs = nullptr;
    const ShaderInfo* fs = nullptr;
    for (const ShaderInfo* s : *shaders) {
        if (s->stage == ShaderStage::Vertex) vs = s;
        if (s->stage == ShaderStage::Fragment) fs = s;
    }
    if (!vs) {
        g_stats.no_vertex++;
        return false;
    }
    std::vector<const ShaderInfo*> swapped;  // NX_SWAP_FS / NX_SKIP_FS (nvn_draw_trace.cpp)
    if (!debug_shader_overrides(shaders, fs, swapped)) return false;
    census_draw(vs, fs);  // AP_SHADER_CENSUS: NX_SHADER_CENSUS
    const ProgramLayout& layout = program_layout(*shaders);

    // NX_SNAP_FS_BEFORE=<hash>[@<first draw>]: snapshot colour target 0 before draws with that fragment shader
    // (what a feedback pass like a tonemap reads), 8 at most.
    {
        static const std::string before = std::getenv("NX_SNAP_FS_BEFORE") ? std::getenv("NX_SNAP_FS_BEFORE") : "";
        static const uint64_t from = before.find('@') != std::string::npos
                                         ? std::strtoull(before.c_str() + before.find('@') + 1, nullptr, 10) : 0;
        static int taken = 0;
        bool match = (fs && before.compare(0, 16, fs->hash) == 0) || before.compare(0, 16, vs->hash) == 0;
        if (!before.empty() && match && g_stats.total >= from && taken < 8 &&
            t.color_count && t.colors[0])
            if (GpuImage* img = image_of(t.colors[0])) {
                taken++;
                draw_end_rendering(cb, 6);
                debug_snapshot(cb, *img, 0xB0000000ull + g_stats.total);
            }
    }
    // Textures first: an upload or a layout change cannot happen inside the render pass.
    uint32_t gathered = gather_textures(*shaders);
    {   // NX_DUMP_DRAW_TEXTURES=<fs hash>@<draw>: the images the first such draw samples, snapshotted (frames/00000_c00000NN)
        static const char* env = std::getenv("NX_DUMP_DRAW_TEXTURES");
        static int done_count = 0;
        static bool said = false;
        if (env && !said && fs) said = true, log("nvn: draw-textures watch %s, first fs %s total %llu", env, fs->hash.c_str(), (unsigned long long)g_stats.total);
        if (env && done_count < 6 && fs && std::strncmp(env, fs->hash.c_str(), 16) == 0 && env[16] == '@' &&
            g_stats.total >= std::strtoull(env + 17, nullptr, 10)) {
            const uint64_t tag = uint64_t(done_count++) << 8;
            draw_end_rendering(cb, 6);
            for (size_t k = 0; k < g_textures.resolved.size(); k++) {
                const ResolvedTexture& r = g_textures.resolved[k];
                GpuImage* img = r.texture ? image_of(r.texture) : nullptr;
                log("draw textures %zu: texture %llx image %p %ux%u fmt %d levels %u layers %u uploaded %d rendered %d", k,
                    (unsigned long long)r.texture, (void*)img, img ? img->width : 0, img ? img->height : 0,
                    img ? int(img->format) : 0, img ? img->levels : 0, img ? img->layers : 0, img ? int(img->uploaded) : 0,
                    img ? int(img->rendered) : 0);
                if (img)
                    for (uint32_t l = 0; l < (img->layers > 1 ? std::min(img->layers, 12u) : 1u); l++) {
                        g_snap_layer = l, g_snap_level = 0;
                        debug_snapshot(cb, *img, 0xC0000000ull + tag * 4096 + k * 16 + l);
                    }
                g_snap_layer = 0;
            }
        }
    }
    // A pass that neither tests nor writes depth but keeps its depth image bound while sampling that same image (the
    // world map's depth-to-colour linearization, fs 0aa56d1b): on Metal the image is then attached and read in one
    // encoder, which is undefined, and the copy came out 0 everywhere; the composite then took the player for
    // occluded (a flat silhouette, issue #50; DEBUG-2.md #67). The depth is unused: the pass runs without it.
    // NX_KEEP_SAMPLED_DEPTH=1: as before.
    Targets detached;
    const Targets& tt = [&]() -> const Targets& {
        static const bool keep = std::getenv("NX_KEEP_SAMPLED_DEPTH") != nullptr;
        const DepthStencilInfo& d = g_state.depth;
        if (keep || !t.depth || d.depth_test || d.depth_write || d.stencil_test) return t;
        GpuImage* dimg = image_of(t.depth);
        if (!dimg) return t;
        for (const ResolvedTexture& r : g_textures.resolved)
            if (r.texture && image_of(r.texture) == dimg) {
                static uint64_t n = 0;
                if (n++ == 0) log("nvn: a pass samples its own unused depth image: drawn without it (#50)");
                detached = t, detached.depth = 0;
                return detached;
            }
        return t;
    }();
    vertex_read_barrier(cb, vs);  // G4
    g_uw_wide = false;  // NX_ULTRAWIDE: is this draw's target a widened one (viewport, scissor, clears, vs scale)
    if (uw_on()) {
        GpuImage* wi = t.color_count && t.colors[0] ? image_of(t.colors[0]) : (t.depth ? image_of(t.depth) : nullptr);
        g_uw_wide = wi && wi->uw;
    }
    bool need_break = gathered & kNeedBreak;
    // AP_FEEDBACK_COPY: a texture this draw samples is one of its targets: the pass ends and the target is copied
    const uint32_t feedback = feedback_find(tt);
    if (feedback && feedback_copy_on()) need_break = true;
    if (gathered & kSampledPending) clears_flush(cb);  // cleared (and stored) before it is sampled
    static const bool bytes = std::getenv("NX_TARGETS_MEMCMP") != nullptr;  // bisecting
    bool targets_changed = !g_rendering || (bytes ? std::memcmp(&g_pass, &tt, sizeof tt) != 0 : !targets_same(g_pass, tt));
    if (g_rendering && (need_break || targets_changed)) {
        (targets_changed ? g_stats.breaks_targets : g_stats.breaks_textures)++;
        draw_end_rendering(cb, 1);
    }
    feedback_copy(cb, feedback, fs);  // AP_FEEDBACK_COPY: the copies sampled_view reads for this draw

    build_sets(cb, *shaders, layout);
    feedback_done();  // AP_FEEDBACK_COPY
    // Vertex and index data before the pass begins: a range a dispatch of this submit wrote may need a GPU copy
    // (nvn_written.cpp), which cannot be recorded inside a pass.
    DrawInputs in;
    if (!draw_inputs_shared(cb, vs, indexed, c, in)) {
        g_stats.no_indices++;
        return false;
    }
    check_vertex_ranges(vs, fs, indexed, c, in);  // NX_CHECK_VERTS (nvn_written.cpp)
    if (!g_rendering) {
        if (gpu_profile_on()) {
            GpuImage* img = t.color_count && t.colors[0] ? image_of(t.colors[0]) : nullptr;
            char label[128];
            std::snprintf(label, sizeof label, "%ux%u L%u fs %s", img ? img->width : 0, img ? img->height : 0,
                          t.views.level[0], fs ? fs->hash.c_str() : "-");
            gpu_profile_mark(cb, label);
        }
        begin_rendering(cb, tt);
    }

    // Pipeline.
    PipelineKey key;
    std::memset(&key, 0, sizeof key);  // the key is compared byte for byte
    key.vs = vs, key.fs = fs;
    key.topology = mode;
    key.attrib_count = uint32_t(std::min<size_t>(g_state.attribs.size(), 16));
    std::copy_n(g_state.attribs.begin(), key.attrib_count, key.attribs);
    key.stream_count = uint32_t(std::min<size_t>(g_state.streams.size(), 16));
    std::copy_n(g_state.streams.begin(), key.stream_count, key.streams);
    std::copy_n(g_state.blend, 8, key.blend);
    key.color = g_state.color, key.mask = g_state.mask, key.depth = g_state.depth, key.polygon = g_state.polygon;
    key.color_count = t.color_count, key.depth_clamp = g_state.depth_clamp;
    key.alpha_to_coverage = g_state.alpha_to_coverage;
    for (uint32_t k = 0; k < t.color_count; k++) {
        GpuImage* img = t.colors[k] ? image_of(t.colors[k]) : nullptr;
        key.color_formats[k] = img ? view_format(*img, t.views.format[k]) : unused_slot_format();
        if (img && (img->nvn_format == 0x3f || t.views.format[k] == 0x3f)) key.ufloat_colors |= 1u << k;  // G4
    }
    GpuImage* dimg = tt.depth ? image_of(tt.depth) : nullptr;
    key.depth_format = dimg && dimg->aspect != VK_IMAGE_ASPECT_COLOR_BIT ? dimg->format : VK_FORMAT_UNDEFINED;
    // NX_ULTRAWIDE. The world is widened by the camera aspect patch (nvn_ultrawide.cpp), so only the 16:9 UI is
    // squeezed by 1/k (centred safe area). The UI is drawn into small BGRA8 layer targets (430x180 for the HUD, never
    // widened) and composited into the scene target by a quad: the vertex shaders seen drawing into such layer targets
    // are the "UI" ones, and a UI quad into a widened target that does not sample a widened texture is squeezed.
    // NX_UW_CAMERA=0 (no camera patch): every geometry draw is squeezed, a world-and-UI shrink.
    static const bool cam_patch = !(std::getenv("NX_UW_CAMERA") && std::getenv("NX_UW_CAMERA")[0] == '0');
    if (uw_on() && cam_patch && !g_uw_wide && t.color_count && t.colors[0]) {
        const Texture* lt = get<Texture>(t.colors[0]);
        if (lt && lt->format == 0x25 && (lt->flags & 8)) uw_ui_vertex_shader(vs);
    }
    // NX_UW_UI=learn: only the vertex shaders learned above; default: every draw without depth test (screen-space UI).
    static const bool ui_learn = std::getenv("NX_UW_UI") && std::string(std::getenv("NX_UW_UI")) == "learn";
    const bool ui_pick = !cam_patch || (ui_learn ? uw_is_ui_vertex_shader(vs) : !g_state.depth.depth_test);
    if (g_uw_wide && uw_vs_scaled(vs) && ui_pick) {
        // A short draw (a triangle or a quad) that samples a widened render target is a screen-space pass (post
        // chain, composite): it already covers the widened target.
        bool samples_wide = false;
        const uint64_t count = indexed ? uint64_t(c.i[0]) : uint64_t(c.i[1]);
        if (count <= 6)
            for (const ResolvedTexture& r : g_textures.resolved)
                if (r.texture)
                    if (GpuImage* si = image_of(r.texture); si && si->uw) samples_wide = true;
        if (!samples_wide) key.uw_x = 1.0f / uw_factor();
    }
    if (uw_on()) {  // NX_UW_TRACE=<first draw>:<count>: draws (wide = a widened target)
        static const char* e = std::getenv("NX_UW_TRACE");
        static uint64_t from = 0, n = 0;
        static bool init = [&] { if (e) std::sscanf(e, "%lu:%lu", &from, &n); return true; }();
        (void)init;
        if (e && g_stats.total >= from && g_stats.total < from + n) {
            GpuImage* wi = t.color_count && t.colors[0] ? image_of(t.colors[0]) : nullptr;
            const Texture* tx = t.color_count && t.colors[0] ? get<Texture>(t.colors[0]) : nullptr;
            std::string smp;
            for (const ResolvedTexture& r : g_textures.resolved) {
                GpuImage* si = r.texture ? image_of(r.texture) : nullptr;
                char bb[48];
                const Texture* st = r.texture ? get<Texture>(r.texture) : nullptr;
                std::snprintf(bb, sizeof bb, " %ux%u%s(f%x,fmt%x,%llx)", si ? si->width : 0, si ? si->height : 0, si && si->uw ? "w" : "", st ? st->flags : 0, st ? st->format : 0, (unsigned long long)r.texture);
                smp += bb;
            }
            log("uwsamples:%s", smp.c_str());
            log("uwdraw %llu vs %s fs %s %s count %d tgt %ux%u fl %x fmt %x wide %d scaled %d dt %d dw %d bl %d vp %d %d %d %d", (unsigned long long)g_stats.total,
                vs->hash.c_str(), fs ? fs->hash.c_str() : "-", indexed ? "idx" : "arr", indexed ? c.i[0] : c.i[1],
                wi ? wi->width : 0, wi ? wi->height : 0, tx ? tx->flags : 0, wi ? wi->nvn_format : 0, g_uw_wide ? 1 : 0, key.uw_x > 0 ? 1 : 0,
                g_state.depth.depth_test, g_state.depth.depth_write, g_state.color.blend_enable[0],
                g_state.viewport[0], g_state.viewport[1], g_state.viewport[2], g_state.viewport[3]);
        }
    }
    VkPipeline pipeline = graphics_pipeline(key, layout);
    if (!pipeline) {
        g_stats.no_pipeline++;
        return false;
    }

    if (g_bound.cb != cb || draw_slow(kSlowState)) g_bound = Bound{}, g_bound.cb = cb;
    if (g_bound.pipeline != pipeline) {
        p_vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, pipeline);
        g_bound.pipeline = pipeline, g_state_set++;
    } else {
        g_state_kept++;
    }
    bind_sets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, layout);

    // The vertex buffers resolved above, plus the zero stream (binding 15).
    for (uint32_t s = 0; s < 15; s++)
        if (in.used >> s & 1) bind_vertex(cb, s, in.vertex[s]);
    bind_vertex(cb, 15, zero_stream());

    VkViewport vp{0, 0, float(g_pass_extent.width), float(g_pass_extent.height), 0, 1};
    if (g_state.has_viewport)
        vp = {float(g_state.viewport[0]), float(g_state.viewport[1]), float(g_state.viewport[2]),
              float(g_state.viewport[3]), g_state.depth_near, g_state.depth_far};
    // NVN's upper-left window origin (what Wonder sets) maps NDC +Y to the top of the render target, like D3D;
    // Vulkan maps it to the bottom. A negative-height viewport gives NVN's mapping, and with it NVN's front faces.
    // (Before this, the front face was inverted instead: triangles were culled right, but every render target was
    // upside down, which the post chain undid in some scenes and not in others: the first course showed a
    // mirrored sky.)
    VkRect2D sc{{0, 0}, g_pass_extent};
    if (g_state.has_scissor)
        sc = {{std::max(0, g_state.scissor[0]), std::max(0, g_state.scissor[1])},
              {uint32_t(std::max(0, g_state.scissor[2])), uint32_t(std::max(0, g_state.scissor[3]))}};
    if (g_uw_wide) {  // NX_ULTRAWIDE: the guest's 16:9 pixel spans, widened
        if (g_state.has_viewport) {
            int32_t x = int32_t(vp.x), w = int32_t(vp.width);
            uw_span(x, w, g_pass_extent.width);
            vp.x = float(x), vp.width = float(w);
        }
        if (g_state.has_scissor) {
            int32_t x = sc.offset.x, w = int32_t(sc.extent.width);
            uw_span(x, w, g_pass_extent.width);
            sc.offset.x = x, sc.extent.width = uint32_t(w);
        }
    }
    // Lower-left origin: window y counts from the bottom, which is row 0 of the target, as a positive Vulkan
    // viewport already maps it; the window texture is turned upright at present (nvn_vk.cpp).
    if (!origin_lower_left()) vp.y += vp.height, vp.height = -vp.height;
    set_dynamic(cb, vp, sc);

    trace_skin(indexed, c, vs, fs);
    {   // AP_MOUSE_BACK: a draw that samples a tagged texture (the help bar) = a submenu is open
        static const bool scan = [] { const char* e = std::getenv("NX_MOUSE_BACK"); return !(e && e[0] == '0'); }();
        const uint64_t bar_now = g_frame.load(std::memory_order_relaxed) + 1;
        if (scan && g_help_bar_frame.load(std::memory_order_relaxed) != bar_now)
            for (const ResolvedTexture& r : g_textures.resolved) {
                GpuImage* s = r.texture ? image_of(r.texture) : nullptr;
                if (s && s->filter_tag) {
                    g_help_bar_frame.store(bar_now, std::memory_order_relaxed);
                    break;
                }
            }
    }
    if (indexed) {
        uint32_t count = uint32_t(c.i[0]);
        if (g_bound.has_index && g_bound.index.buffer == in.index.buffer && g_bound.index.offset == in.index.offset &&
            g_bound.index_type == in.index_type) {
            g_state_kept++;
        } else {
            p_vkCmdBindIndexBuffer(cb, in.index.buffer, in.index.offset, in.index_type);
            g_bound.has_index = true, g_bound.index = in.index, g_bound.index_type = in.index_type, g_state_set++;
        }
        bool q = zero_draws_on() && zero_draws_begin(cb, vs->hash + " " + (fs ? fs->hash : std::string("-")));
        p_vkCmdDrawIndexed(cb, count, uint32_t(std::max(1, c.i[3])), 0, c.i[1], uint32_t(c.i[2]));
        if (q) zero_draws_end(cb);
    } else {
        bool q = zero_draws_on() && zero_draws_begin(cb, vs->hash + " " + (fs ? fs->hash : std::string("-")));
        p_vkCmdDraw(cb, uint32_t(c.i[1]), uint32_t(std::max(1, c.i[3])), uint32_t(c.i[0]), uint32_t(c.i[2]));
        if (q) zero_draws_end(cb);
    }
    g_stats.done++;
    // AP_HUD_GLYPHS: drawing a tagged texture into a target of its size (the game's cached copy) makes that target
    // derived: it follows the game's hook from then on (rewrite_derived, nvn_pipeline.cpp).
    if (t.color_count && t.colors[0])
        for (const ResolvedTexture& r : g_textures.resolved) {
            GpuImage* src = r.texture ? image_of(r.texture) : nullptr;
            if (!src || !src->filter_tag || src->filter_derived) continue;
            GpuImage* dst = image_of(t.colors[0]);
            if (!dst || dst == src || dst->width != src->width || dst->height != src->height ||
                (dst->filter_tag && !dst->filter_derived))
                break;
            // generation 0: rewritten at its first use (the game may have drawn the texture as it came from the romfs)
            dst->filter_tag = src->filter_tag, dst->filter_derived = true, dst->filter_generation = 0;
            static int derived = 0;
            if (derived++ < 8)
                log("nvn: render target %llx (%ux%u) drawn from a game-chosen texture (tag %016llx): it follows the game",
                    (unsigned long long)t.colors[0], dst->width, dst->height, (unsigned long long)src->filter_tag);
            static const bool dump = std::getenv("NX_HUD_DUMP") != nullptr;  // with NX_SNAP_RAW=1: frames/00000_d*.raw
            if (dump && derived <= 8) draw_end_rendering(cb, 6), debug_snapshot(cb, *dst, 0xD0000000ull + derived);
            break;
        }
    // AP_TITLE_CLICK (apply_title_click.py): a render target drawn from a watched texture at its own size is the game's
    // copy of it and takes its tag; a draw that samples a tagged copy is told to the game (g_draw_watch).
    if (DrawWatch dw = g_draw_watch.load(std::memory_order_acquire)) {
        GpuImage* dst = t.color_count && t.colors[0] ? image_of(t.colors[0]) : nullptr;
        for (const ResolvedTexture& r : g_textures.resolved) {
            GpuImage* src = r.texture ? image_of(r.texture) : nullptr;
            if (!src || !src->watch_tag || src == dst) continue;
            if (!src->watch_copy) {
                if (dst && !dst->watch_tag && dst->width == src->width && dst->height == src->height)
                    dst->watch_tag = src->watch_tag, dst->watch_copy = true;
                continue;
            }
            const float* c3 = nullptr;
            uint32_t floats = 0;
            if (const Range& u = g_state.uniforms[0][0]; u.address)
                if (const uint8_t* f = guest_bytes(u.address))
                    c3 = reinterpret_cast<const float*>(f), floats = uint32_t(std::min<uint64_t>(u.size / 4, 16));
            dw(src->watch_tag, vs->hash.c_str(), c3, floats, src->width, src->height, key.uw_x);
        }
    }
    g_pass_written |= ((1u << t.color_count) - 1) | (g_state.depth.depth_write || g_state.depth.stencil_test ? 1u << 8 : 0);
    // NX_SNAP_FS=<hash>,<hash>[@<first draw>]: also snapshot after draws with those fragment shaders (8 at most, or
    // NX_SNAP_FS_MAX).
    static const std::string snap_fs = std::getenv("NX_SNAP_FS") ? std::getenv("NX_SNAP_FS") : "";
    static const uint64_t snap_from = snap_fs.find('@') != std::string::npos
                                          ? std::strtoull(snap_fs.c_str() + snap_fs.find('@') + 1, nullptr, 10) : 0;
    static int snap_count = 0;
    static const int snap_max = std::getenv("NX_SNAP_FS_MAX") ? std::atoi(std::getenv("NX_SNAP_FS_MAX")) : 8;
    bool snap_by_fs = !snap_fs.empty() && g_stats.done >= snap_from && snap_count < snap_max &&
                      ((fs && snap_fs.find(fs->hash) != std::string::npos) ||
                       snap_fs.find(vs->hash) != std::string::npos) &&
                      ++snap_count;  // the vertex shader's hash matches too
    if ((snap_by_fs || snap_follow(t, vs, fs, g_textures.handles) || debug_snap_wanted(g_stats.done)) && t.color_count && t.colors[0])
        if (GpuImage* snap = image_of(t.colors[0])) draw_end_rendering(cb, 6), debug_snapshot(cb, *snap, g_stats.done);
    // NX_DUMP_ON_TARGET=<hex NVNtexture*>: every NX_DUMP_FRAMES-th draw into it asks for NX_DUMP_TEXTURES to be read
    // back right after this submit (before later frames change them).
    static const char* dump_env = std::getenv("NX_DUMP_ON_TARGET");
    static const uint64_t dump_target = dump_env ? std::strtoull(dump_env, nullptr, 16) : 0;
    if (dump_target && t.colors[0] == dump_target) g_dump_request = ++g_dump_draws;
    // NX_DUMP_ON_FS=<fs hash>[,...]: a draw with one of these fragment shaders dumps its target 0 and what it samples.
    static const std::string dump_fs = [] { const char* e = std::getenv("NX_DUMP_ON_FS"); return std::string(e ? e : ""); }();
    static const uint64_t dump_from = [] { const char* e = std::getenv("NX_DUMP_FROM"); return e ? std::strtoull(e, nullptr, 10) : 0; }();
    if (!dump_fs.empty() && fs && g_frame >= dump_from && dump_fs.find(fs->hash) != std::string::npos && g_dump_draws < 400 &&
        t.colors[0] && image_of(t.colors[0]) && (std::getenv("NX_DUMP_ANY") || image_of(t.colors[0])->view_type == VK_IMAGE_VIEW_TYPE_CUBE ||
                                                           image_of(t.colors[0])->view_type == VK_IMAGE_VIEW_TYPE_CUBE_ARRAY)) {
        debug_dump_add(t.colors[0]);
        for (const ResolvedTexture& r : g_textures.resolved) debug_dump_add(r.texture);
        g_dump_request = ++g_dump_draws;
    }
    trace_draw(t, mode, indexed, c, vs, fs, g_textures.bindings, g_textures.handles);
    return true;
}

}  // namespace

void draw_end_submit() {  // after the submit's fence: compute results to guest memory, debug snapshots
    debug_snapshots_write();
    for (const WriteBack& w : draw_take_write_backs()) {
        trace_nan_write_back(w.from, w.to, w.size);
        apply_write_back(w);
    }
}

std::vector<WriteBack> draw_take_write_backs() {  // an asynchronous submit copies them when it is retired
    std::vector<WriteBack> v = written_take();  // one per written range (disjoint), then NX_COMPUTE_SEPARATE's
    v.insert(v.end(), separate_write_backs().begin(), separate_write_backs().end());
    separate_write_backs().clear();
    return v;
}

void draw_begin_submit() {
    g_rendering = false;
    g_vertex_pending = false, g_vertex_visible_at = g_pass_serial;  // each command buffer begins with a full barrier
    g_bound = Bound{};  // a new command buffer
    submit_lists_reset();
    sets_begin_submit();
    clears_begin_submit();
    g_submit_ns = plat::monotonic_ns();
    dedup_reset();
    written_reset();
    pipeline_begin_submit();
}

uint64_t recorded_draws();

void draw_log_stats() {
    if (g_vertex_barriers) log("nvn passes: %llu vertex-read barriers (G4)", (unsigned long long)g_vertex_barriers);
    dedup_log();
    render_pass_log();
    written_log();
    sampled_ready_log();
    sets_log();
    feedback_log();  // AP_FEEDBACK_COPY
    if (g_state_set + g_state_kept)
        log("nvn: draw state: %llu binds and sets recorded, %llu already in place", (unsigned long long)g_state_set,
            (unsigned long long)g_state_kept);
    g_state_set = g_state_kept = 0;
    clears_log();
    log("nvn passes ended: %llu submit end, %llu draw, %llu dispatch, %llu clear of other targets, %llu clear larger than "
        "the pass, %llu copy, %llu snapshot, %llu SetRenderTargets", (unsigned long long)g_pass_ends[0],
        (unsigned long long)g_pass_ends[1], (unsigned long long)g_pass_ends[2], (unsigned long long)g_pass_ends[3],
        (unsigned long long)g_pass_ends[4], (unsigned long long)g_pass_ends[5], (unsigned long long)g_pass_ends[6],
        (unsigned long long)g_pass_ends[7]);
    Stats& t = g_stats;
    log("nvn draws: %llu recorded, %llu replayed:", (unsigned long long)recorded_draws(), (unsigned long long)t.total);
    log("nvn draws: %llu total, %llu done, %llu no program, %llu no vertex shader, %llu no pipeline, %llu no indices",
        (unsigned long long)t.total, (unsigned long long)t.done, (unsigned long long)t.no_program,
        (unsigned long long)t.no_vertex, (unsigned long long)t.no_pipeline, (unsigned long long)t.no_indices);
    log("nvn passes: %llu ended by a draw's texture uploads or layout changes, %llu by new targets, %llu dispatches",
        (unsigned long long)t.breaks_textures, (unsigned long long)t.breaks_targets, (unsigned long long)t.dispatches);
}

void pass_end_only(VkCommandBuffer cb, int reason) {
    if (!g_rendering) return;
    g_pass_ends[reason & 7]++, trace_pass("end: reason", g_pass, uint32_t(reason), 0);
    if (g_render_pass)
        p_vkCmdEndRenderPass(cb);
    else
        p_vkCmdEndRendering(cb);
    g_rendering = false;
    // What the pass wrote is read by what follows (sampled, copied, loaded by the next pass), and what it sampled may
    // be rendered over next. The images stay GENERAL, so transition() records no barrier. Metal (MoltenVK) and the
    // Intel driver ordered passes anyway; NVIDIA overlaps them, and later passes read half-written tiles: the course
    // HUD in blocks (DEBUG-2 #71). NX_NO_PASS_BARRIER=1: none, as before (bisecting).
    // Narrow (PHASE4.md G4; NX_PASS_BARRIER_NARROW=1): the later stages only, so the next pass's vertex work and
    // binning may start while this one finishes. A draw whose vertex shader samples a rendered image gets a barrier
    // of its own first (vertex_read_barrier). By default ALL_COMMANDS, as before.
    static const bool no_barrier = std::getenv("NX_NO_PASS_BARRIER") != nullptr;
    if (!no_barrier) {
        VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        mb.srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT |
                           VK_ACCESS_SHADER_WRITE_BIT;
        mb.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
        VkPipelineStageFlags dst = narrow_pass_barrier()
                                       ? VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT | VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT |
                                             VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT |
                                             VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT | VK_PIPELINE_STAGE_TRANSFER_BIT |
                                             VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT
                                       : VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        p_vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT, dst, 0, 1, &mb, 0, nullptr, 0, nullptr);
        g_vertex_pending |= narrow_pass_barrier();
    }
    g_pass_serial++;
    for (uint32_t k = 0; k < 9; k++)  // this pass's targets only (the other slots may name freed images)
        if ((k < g_pass.color_count || (k == 8 && g_pass.depth)) && g_pass_images[k])
            g_pass_images[k]->rendered_at = g_pass_serial;
    gpu_profile_mark(cb, "outside passes (clears, uploads, copies)");
}
void draw_end_rendering(VkCommandBuffer cb, int reason) {  // and the pending clears (nvn_clears.cpp)
    pass_end_only(cb, reason);
    clears_flush(cb);
}
bool pass_open() { return g_rendering; }
bool pass_open_on(const Targets& t) { return g_rendering && targets_same(g_pass, t); }
VkExtent2D pass_extent() { return g_pass_extent; }
void pass_begin(VkCommandBuffer cb, const Targets& t) { begin_rendering(cb, t); }
// After a clear inside the pass (nvn_clears.cpp). A masked one is a fullscreen draw with its own pipeline, viewport
// and scissor (nvn_mask_clear.cpp): the next draw sets everything again.
void pass_mark_written(uint32_t bits) { g_pass_written |= bits, g_bound = Bound{}; }

bool replay::pass_wrote(const GpuImage* img) {
    if (!g_rendering || !img) return false;
    uint32_t hit = g_pass.depth && g_pass_images[8] == img ? 1u << 8 : 0;
    for (uint32_t c = 0; c < g_pass.color_count; c++)
        if (g_pass.colors[c] && g_pass_images[c] == img) hit |= 1u << c;
    return (hit & g_pass_written) != 0;
}

uint64_t submit_start_ns() { return g_submit_ns; }

// Entry points of the draws and dispatches for draw_command (nvn_draw_state.cpp).
bool draw_call(VkCommandBuffer cb, const Targets& t, uint32_t mode, bool indexed, const Cmd& c) {
    return draw(cb, t, mode, indexed, c);
}
void dispatch_call(VkCommandBuffer cb, const Cmd& c) { dispatch(cb, c); }

uint64_t draw_take_dump_request() {
    uint64_t r = g_dump_request;
    g_dump_request = 0;
    return r;
}

}  // namespace nx::nvn
