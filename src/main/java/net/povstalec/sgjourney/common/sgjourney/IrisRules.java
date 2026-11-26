package net.povstalec.sgjourney.common.sgjourney;

public final class IrisRules
{
    private IrisRules() {}

    public static boolean visible(boolean renderWhenOpen, float progress, boolean hasTexture)
    {
        return (renderWhenOpen || progress != 0) && hasTexture;
    }

    public static float closingFraction(float progress, float maximum)
    {
        return (maximum - progress) / maximum;
    }
}
