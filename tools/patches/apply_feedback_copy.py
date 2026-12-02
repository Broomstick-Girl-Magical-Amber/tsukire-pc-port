"""apply_feedback_copy.py - draws that sample their own render target read a copy of it (AP_FEEDBACK_COPY).

Why: the game blends some layers by hand (overlay, multiply, screen...): the fragment shader samples the colour target
it is drawing into (binding 129, fp_t_tcb_A) and writes the mix. NVN allows it after a texture barrier; in Vulkan,
sampling an image while it is an attachment of the same pass is undefined. The images stay in GENERAL and the pass is
only ended when an earlier draw of the pass wrote the image, so the draw itself still reads the image it writes. On
tile-based GPUs (PowerVR) that read races with the tiles being stored: small black squares that move every frame.
A test shader that only copied the destination back still drew squares, so it is the read, not the shader's maths.

What changes (every platform; NX_FEEDBACK_COPY=0 in the environment or config.txt gives the old behaviour):
  - runtime/src/nvn/nvn_draw.cpp: before a draw, if a texture it samples is one of its colour targets, the pass is
    ended and the target is copied (vkCmdCopyImage, every level and layer) to an image of its own (one per target,
    same shape and format, made once and reused); the draw samples the copy, i.e. the target as it was before the
    draw, which is what NVN gives after its texture barrier.
    Logged once: "nvn: feedback copy on (AP_FEEDBACK_COPY; NX_FEEDBACK_COPY=0 turns it off)".
    With the other draw statistics (every few hundred frames), when there were such draws:
      nvn: feedback (AP_FEEDBACK_COPY): 240 draws sampled their own target since the last report, 240 copied,
           0 not copied (NX_FEEDBACK_COPY=0), 0 without a copy image; 2 copy images; fs 6371bd1eede9d38b x240
  - runtime/src/nvn/nvn_pipeline.cpp: sampled_view takes the copy for those images during that draw.
  - ../tools/recomp_tsukihime.ps1: two $Markers rows, after the nvn_objects.cpp row of apply_packaged_layout.py.

Idempotent (marker AP_FEEDBACK_COPY), all or nothing, keeps CRLF and BOM, refuses if an anchor is missing;
--remove leaves the files byte for byte as they were.

Usage (in <root>):
  python tools\\patches\\apply_feedback_copy.py            then rebuild (the Android library: build_apk.ps1)
  python tools\\patches\\apply_feedback_copy.py --remove
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _patch import run  # noqa: E402

MARK = "AP_FEEDBACK_COPY"

DRAW = "runtime/src/nvn/nvn_draw.cpp"
PIPE = "runtime/src/nvn/nvn_pipeline.cpp"
RECO = "../tools/recomp_tsukihime.ps1"

HELPERS_ANCHOR = "bool draw(VkCommandBuffer cb, const Targets& t, uint32_t mode, bool indexed, const Cmd& c) {\n"
HELPERS = """// AP_FEEDBACK_COPY (apply_feedback_copy.py): a draw that samples one of its own colour targets (the game's hand-made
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

"""

FIND_OLD = "    bool need_break = gathered & kNeedBreak;\n"
FIND_NEW = """    bool need_break = gathered & kNeedBreak;
    // AP_FEEDBACK_COPY: a texture this draw samples is one of its targets: the pass ends and the target is copied
    const uint32_t feedback = feedback_find(tt);
    if (feedback && feedback_copy_on()) need_break = true;
"""

COPY_OLD = """        draw_end_rendering(cb, 1);
    }

    build_sets(cb, *shaders, layout);
"""
COPY_NEW = """        draw_end_rendering(cb, 1);
    }
    feedback_copy(cb, feedback, fs);  // AP_FEEDBACK_COPY: the copies sampled_view reads for this draw

    build_sets(cb, *shaders, layout);
    feedback_done();  // AP_FEEDBACK_COPY
"""

LOG_OLD = "    sets_log();\n"
LOG_NEW = "    sets_log();\n    feedback_log();  // AP_FEEDBACK_COPY\n"

PIPE_DECL_OLD = "VkImageView sampled_view(VkCommandBuffer cb, uint64_t texture, const ImageShape& shape, const ViewInfo* view,\n"
PIPE_DECL_NEW = ("GpuImage* feedback_shadow(GpuImage* img);  // AP_FEEDBACK_COPY (nvn_draw.cpp): the copy a draw samples\n\n"
                 + PIPE_DECL_OLD)

PIPE_USE_OLD = "    GpuImage* img = ensure_contents(cb, texture);\n"
PIPE_USE_NEW = ("    GpuImage* img = ensure_contents(cb, texture);\n"
                "    if (img) img = feedback_shadow(img);  // AP_FEEDBACK_COPY: a draw sampling its own target reads a copy\n")

RECO_OLD = """    @('both', 'framework\\runtime\\src\\nvn\\nvn_objects.cpp', 'AP_PACKAGED_LAYOUT', 'apply_packaged_layout.py', $false),
"""
RECO_NEW = """    @('both', 'framework\\runtime\\src\\nvn\\nvn_objects.cpp', 'AP_PACKAGED_LAYOUT', 'apply_packaged_layout.py', $false),
    @('both', 'framework\\runtime\\src\\nvn\\nvn_draw.cpp', 'AP_FEEDBACK_COPY', 'apply_feedback_copy.py', $false),
    @('both', 'framework\\runtime\\src\\nvn\\nvn_pipeline.cpp', 'AP_FEEDBACK_COPY', 'apply_feedback_copy.py', $false),
"""

EDITS = [
    (DRAW, HELPERS_ANCHOR, HELPERS + HELPERS_ANCHOR),
    (DRAW, FIND_OLD, FIND_NEW),
    (DRAW, COPY_OLD, COPY_NEW),
    (DRAW, LOG_OLD, LOG_NEW),
    (PIPE, PIPE_DECL_OLD, PIPE_DECL_NEW),
    (PIPE, PIPE_USE_OLD, PIPE_USE_NEW),
    (RECO, RECO_OLD, RECO_NEW),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)