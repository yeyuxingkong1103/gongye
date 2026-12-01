# -*- coding: utf-8 -*-
"""
绘图工具函数模块
================
本模块只做一件事：把"画卡片、画箭头、画泳道、加标题、存图"这些重复动作封装成函数，
供 generate_diagrams.py 组合出各类架构图 / 流程图 / 泳道图。

设计要点：
1. 统一坐标系：所有图都用 0~100 的 x/y 数据坐标，便于按百分比摆放元素；
2. 统一配色：深蓝主色 + 青色辅助色 + 橙色警示色，保证多张图风格一致；
3. 中文字体：显式指定微软雅黑 / 黑体，避免 matplotlib 默认字体渲染中文出现方块。
"""
import matplotlib

matplotlib.use("Agg")  # 使用无界面后端，服务器/脚本环境也能出图
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

# 中文字体：按优先级注册，Windows 环境首选中微软雅黑
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun"]
plt.rcParams["axes.unicode_minus"] = False  # 负号正常显示

# 全局配色表（十六进制色值），后续所有图都从这里取色
COLORS = {
    "navy": "#12263F",      # 深蓝：主标题 / 核心节点
    "blue": "#1F6FEB",      # 亮蓝：业务模块
    "cyan": "#0FB5BA",      # 青色：数据 / 知识层
    "green": "#2E9E5B",     # 绿色：执行 / 闭环
    "orange": "#E8833A",    # 橙色：告警 / 安全红线
    "purple": "#6E56CF",    # 紫色：模型 / 推理
    "grey": "#6B7785",      # 灰色：辅助说明
    "light": "#F3F6FA",     # 浅灰底：分区背景
    "line": "#93A1B0",      # 连线颜色
}


def new_canvas(width=16.0, height=10.0, bg="#FFFFFF"):
    """创建一块空白画布，返回 (fig, ax)。

    width/height 单位为英寸，默认 16:10，导出 150dpi 后可得到高清图。
    """
    fig, ax = plt.subplots(figsize=(width, height), dpi=150)
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    return fig, ax


def title(ax, text, subtitle=""):
    """在画布顶部写主标题 + 副标题。"""
    ax.text(50, 96.5, text, ha="center", va="center", fontsize=21, fontweight="bold",
            color=COLORS["navy"])
    if subtitle:
        ax.text(50, 92.5, subtitle, ha="center", va="center", fontsize=11,
                color=COLORS["grey"])


def card(ax, x, y, w, h, text, color, fontsize=10.5, text_color="white",
         radius=1.6, lw=0.0, fill_alpha=1.0, bold=False, align="center"):
    """画一张圆角卡片，并在卡片中心写文字。

    参数：
        x, y   —— 卡片左下角坐标（0~100）
        w, h   —— 宽高（0~100）
        text   —— 卡片文字，支持 \n 换行；align 控制水平对齐
        color  —— 卡片填充色
    """
    box = FancyBboxPatch((x, y), w, h,
                         boxstyle="round,pad=0.3,rounding_size=%s" % radius,
                         linewidth=lw, edgecolor="white",
                         facecolor=color, alpha=fill_alpha, zorder=2)
    ax.add_patch(box)
    if align == "left":
        # 左对齐时向内缩进 1.6，适合多行说明文字
        ax.text(x + 1.6, y + h / 2, text, ha="left", va="center", fontsize=fontsize,
                color=text_color, zorder=3, fontweight="bold" if bold else "normal")
    else:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fontsize,
                color=text_color, zorder=3, fontweight="bold" if bold else "normal")


def arrow(ax, start, end, color=None, lw=1.6, style="-|>", rad=0.0, ls="-"):
    """画一条带箭头的连线。

    start / end 为 (x, y) 元组；rad 控制弧度（>0 为逆时针弯曲），便于绕开中间元素。
    """
    color = color or COLORS["line"]
    arr = FancyArrowPatch(start, end,
                          arrowstyle=style, mutation_scale=14,
                          linewidth=lw, color=color, linestyle=ls,
                          connectionstyle="arc3,rad=%s" % rad, zorder=1,
                          shrinkA=2, shrinkB=2)
    ax.add_patch(arr)


def lane(ax, x, y, w, h, label, color=None, fill="#F7F9FC"):
    """画一条水平泳道：左侧竖排角色名 + 右侧活动区域底色。"""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.2,rounding_size=1.0",
                                facecolor=fill, edgecolor="#DCE3EB", linewidth=1.0, zorder=0))
    ax.add_patch(FancyBboxPatch((x, y), 12, h, boxstyle="round,pad=0.2,rounding_size=1.0",
                                facecolor=color or COLORS["blue"], edgecolor="none", zorder=1))
    ax.text(x + 6, y + h / 2, label, ha="center", va="center", fontsize=10,
            color="white", fontweight="bold", rotation=0, zorder=3)


def band(ax, x, y, w, h, label):
    """画一个浅色圆角分区（用于"层"的划分），左上角标注层名。"""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.4",
                                facecolor=COLORS["light"], edgecolor="#DCE3EB",
                                linewidth=1.0, zorder=0))
    ax.text(x + 1.2, y + h - 2.2, label, ha="left", va="center", fontsize=11,
            color=COLORS["navy"], fontweight="bold", zorder=3)


def note(ax, x, y, text, fontsize=9, color=None, ha="left"):
    """写一段纯文字注释（无底色），用于图例、说明。"""
    ax.text(x, y, text, ha=ha, va="center", fontsize=fontsize,
            color=color or COLORS["grey"], zorder=3)


def save(fig, path):
    """按紧凑布局保存图片并关闭画布，避免批量出图时内存堆积。"""
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
    fig.savefig(path, dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)
    print("[OK] 已生成:", path)
